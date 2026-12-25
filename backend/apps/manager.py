"""Unified application lifecycle, independent autostart, and 9-state detection."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import time
from typing import Any, Callable

from .existing import availability
from .cleanup import application_images, prepare_cleanup, remove_images, remove_seafile_proxy
from ..core.config import get_backup_dir, get_config_dir, get_plugin_root, load_config, save_config, sync_portable_manifest
from ..core.errors import AppError, ConflictError, SecurityError, ValidationError
from ..core.files import atomic_write_text, backup_file
from ..core.locks import operation_lock
from ..core.runner import CommandRunner
from ..docker.manager import list_containers, check_project_ownership
from ..storage.guard import verify_mount_guard
from ..storage.manager import inspect_data_directory
from ..immich.settings import public_settings

MANAGED_APPS = ("immich", "seafile")

APP_SPECS = {
    "immich": {
        "display_name": "Immich",
        "unit": "server-manager-immich.service",
        "project": "immich",
        "primary_container": "immich_server",
        "default_port": 2283,
    },
    "seafile": {
        "display_name": "Seafile + OnlyOffice",
        "unit": "server-manager-seafile.service",
        "project": "seafile",
        "primary_container": "seafile",
        "default_port": 8080,
    },
}


def stack_dir_for(app_id: str) -> Path:
    return get_config_dir() / "stacks" / app_id


def systemd_unit_path(app_id: str) -> Path:
    return Path("/etc/systemd/system") / APP_SPECS[app_id]["unit"]


def read_unit_autostart(runner: CommandRunner, unit_name: str) -> dict[str, Any]:
    res = runner.run(
        ["systemctl", "show", unit_name, "--property=LoadState,ActiveState,UnitFileState"],
        timeout=15,
        check=False,
    )
    props = dict(line.split("=", 1) for line in res.stdout.splitlines() if "=" in line)
    loaded = props.get("LoadState") == "loaded"
    enabled = props.get("UnitFileState") == "enabled"
    return {
        "loaded": loaded,
        "enabled": enabled,
        "active_state": props.get("ActiveState", "inactive"),
        "unit_file_state": props.get("UnitFileState", "disabled"),
    }


def install_systemd_unit(
    runner: CommandRunner,
    app_id: str,
    *,
    stack_dir: Path,
    mount_point: str,
    compose_files: list[Path],
    cli_path: Path | None = None,
    systemd_dir: Path = Path("/etc/systemd/system"),
) -> Path:
    """Render and install the dedicated systemd unit with Mount Guard ExecStartPre."""
    spec = APP_SPECS[app_id]
    tmpl_path = get_plugin_root() / "templates" / "systemd" / "stack.service.tmpl"
    template = tmpl_path.read_text(encoding="utf-8")
    compose_args = " ".join(f"-f {p}" for p in compose_files)
    cli = str(cli_path or Path("/usr/local/lib/server-manager/backend/cli.py"))
    rendered = (
        template.replace("{{DISPLAY_NAME}}", spec["display_name"])
        .replace("{{MOUNT_POINT}}", mount_point)
        .replace("{{STACK_DIR}}", str(stack_dir))
        .replace("{{CLI_PATH}}", cli)
        .replace("{{APP_ID}}", app_id)
        .replace("{{PROJECT_NAME}}", spec["project"])
        .replace("{{COMPOSE_ARGS}}", compose_args)
    )
    unit_file = systemd_dir / spec["unit"]
    atomic_write_text(unit_file, rendered, mode=0o644)
    runner.run(["systemctl", "daemon-reload"], timeout=20)
    return unit_file


def app_container(containers, name):
    """Match the primary image even for auto-generated Compose container names."""
    service = name.replace("_", "-")
    for item in containers:
        if item.get("name") == name or item.get("compose_service", "").replace("_", "-") == service:
            return item
    repo = {"immich_server": "immich-server", "seafile": "seafile-mc", "onlyoffice": "documentserver"}[name]
    return next((c for c in containers if c.get("image", "").split("/")[-1].split(":")[0] == repo), {})


def get_app_status(runner: CommandRunner, app_id: str, *, docker_data=None) -> dict[str, Any]:
    """Compute the full 9-state application card status without side effects."""
    if app_id not in APP_SPECS:
        raise ValidationError(f"Nieznana aplikacja: {app_id}")
    spec = APP_SPECS[app_id]
    cfg = load_config()
    app_cfg = cfg["apps"][app_id]
    mp = cfg["storage"]["mount_point"]
    guard = verify_mount_guard(runner, app=app_id, mount_point=mp, check_writable=False, raise_on_error=False)
    unit_info = read_unit_autostart(runner, spec["unit"])
    if docker_data is None:
        docker_data = list_containers(runner, include_stats=True)
    app_containers = docker_data["groups"].get(app_id, [])

    data_scan = inspect_data_directory(Path(mp)) if guard["ok"] else None
    has_data = bool(data_scan and data_scan[app_id]["found"])
    compose_dir = Path(app_cfg.get("compose_dir") or stack_dir_for(app_id))
    has_compose = (compose_dir / "compose.yaml").is_file() or (compose_dir / "docker-compose.yml").is_file()

    running_count = sum(1 for c in app_containers if c["running"])
    unhealthy = [c["name"] for c in app_containers if c["health"] == "unhealthy"]
    starting = [c["name"] for c in app_containers if c["health"] == "starting"]

    # Determine one of the 9 exact states from Section 26.4
    if not guard["ok"]:
        install_state = "storage_unavailable"
        runtime_state = "blocked"
    elif not app_containers and (not has_compose or (not has_data and not app_cfg.get("installed"))):
        install_state = "not_installed_data_found" if has_data else "not_installed_clean"
        runtime_state = "not_installed"
    elif not app_containers and has_compose and has_data:
        install_state = "recovery_needed"
        runtime_state = "stopped"
    elif unhealthy:
        install_state = "repair_needed"
        runtime_state = "degraded"
    elif app_containers and running_count == len(app_containers):
        install_state = "running"
        runtime_state = "starting" if starting else "running"
    elif app_containers and running_count == 0:
        install_state = "stopped"
        runtime_state = "stopped"
    else:
        install_state = "partial"
        runtime_state = "partial"

    setup = {}
    if app_id == "immich" and data_scan:
        setup = public_settings(mp, data_scan)
    elif app_id == "seafile" and has_data and install_state in ("recovery_needed","not_installed_data_found"):
        from ..seafile.manager import load_seafile_versions
        from ..seafile.recovery import public_recovery
        setup = public_recovery(mp, data_scan, load_seafile_versions())
    primary = app_container(app_containers, spec["primary_container"])
    detected_version = (primary or {}).get("image_tag") or app_cfg.get("version") or ""

    return {
        "app": app_id,
        "setup": setup,
        "external": any(not c["managed"] for c in app_containers),
        "log_container": primary.get("name", ""),
        "existing": availability(app_id, app_containers) if app_containers and any(not c["managed"] for c in app_containers) else None,
        "display_name": spec["display_name"],
        "install_state": install_state,
        "installed": (bool(app_containers or has_compose or app_cfg.get("installed")) if not guard["ok"]
                      else install_state not in ("not_installed_clean", "not_installed_data_found")),
        "can_remove_files": bool(guard["ok"] and app_cfg.get("installed") and app_cfg.get("managed")
                                 and has_compose and unit_info["loaded"] and all(c["managed"] for c in app_containers)),
        "storage_mode": guard.get("mode","external"),
        "storage_uuid": guard["mount"].get("uuid",""),
        "runtime_state": runtime_state,
        "health": "unhealthy" if unhealthy else ("starting" if starting else ("healthy" if runtime_state == "running" else "unknown")),
        "autostart": unit_info["enabled"],
        "unit_loaded": unit_info["loaded"],
        "version": detected_version,
        "port": app_cfg.get("port", spec["default_port"]),
        "data_path": f"{mp}/{app_id}",
        "compose_dir": str(compose_dir),
        "has_data": has_data,
        "storage_ok": guard["ok"],
        "storage_errors": guard["errors"],
        "last_updated": app_cfg.get("last_updated"),
        "containers": app_containers,
        "cpu_summary": ", ".join(f"{c['name']}: {c['cpu_percent']}" for c in app_containers if c.get("cpu_percent")),
        "ram_summary": ", ".join(f"{c['name']}: {c['mem_usage']}" for c in app_containers if c.get("mem_usage")),
    }


def list_apps_status(runner: CommandRunner) -> list[dict[str, Any]]:
    snapshot = list_containers(runner, include_stats=True)
    return [get_app_status(runner, app_id, docker_data=snapshot) for app_id in MANAGED_APPS]


def set_app_autostart(runner: CommandRunner, app_id: str, enabled: bool) -> dict[str, Any]:
    """
    Toggle autostart strictly independently of current runtime state (Section 8.1).
    NEVER starts or stops the application. Enforces container restart policy = 'no'
    so Docker daemon never overrides systemd autostart on server reboot.
    """
    if app_id not in APP_SPECS:
        raise ValidationError(f"Nieznana aplikacja: {app_id}")
    spec = APP_SPECS[app_id]
    with operation_lock(app_id), operation_lock("storage"):
        check_project_ownership(runner, app_id)
        unit_info = read_unit_autostart(runner, spec["unit"])
        if not unit_info["loaded"]:
            raise AppError(
                f"Jednostka systemd {spec['unit']} nie jest jeszcze zainstalowana.",
                code="UNIT_NOT_FOUND",
                remediation="Zainstaluj lub zaimportuj aplikację, aby utworzyć jednostkę autostartu.",
            )
        # Ensure Docker containers will not self-restart on boot outside systemd
        docker_data = list_containers(runner, include_stats=False)
        for cont in docker_data["groups"].get(app_id, []):
            if not cont["managed"]:
                raise ConflictError("Kontener spoza wtyczki. Nie zmieniono autostartu.")
            if cont["restart_policy"] != "no":
                runner.run(["docker", "update", "--restart=no", cont["name"]], timeout=30)

        # Notice: strictly `enable` / `disable` WITHOUT `--now`!
        runner.run(["systemctl", "enable" if enabled else "disable", spec["unit"]], timeout=30)

        cfg = load_config()
        cfg["apps"][app_id]["autostart"] = bool(enabled)
        save_config(cfg)
        guard = verify_mount_guard(runner, app=app_id, check_writable=False, raise_on_error=False)
        if guard["ok"]:
            sync_portable_manifest(cfg)
    return {
        "app": app_id,
        "autostart": bool(enabled),
        "runtime_changed": False,
        "status": get_app_status(runner, app_id),
    }


def control_app(
    runner: CommandRunner,
    app_id: str,
    action: str,
    *,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """
    Start, stop, or restart a managed app without EVER altering its autostart setting.
    Enforces Mount Guard before start/restart.
    """
    if app_id not in APP_SPECS:
        raise ValidationError(f"Nieznana aplikacja: {app_id}")
    if action not in ("start", "stop", "restart"):
        raise ValidationError(f"Nieprawidłowa akcja: {action}")
    spec = APP_SPECS[app_id]

    with operation_lock(app_id), operation_lock("storage"):
        check_project_ownership(runner, app_id)
        if action in ("start", "restart"):
            if log:
                log("Weryfikacja Mount Guard przed uruchomieniem aplikacji…")
            verify_mount_guard(runner, app=app_id)

        unit_info = read_unit_autostart(runner, spec["unit"])
        if not unit_info["loaded"]:
            raise AppError(f"Brak jednostki systemd {spec['unit']}.", code="UNIT_NOT_FOUND")

        if log:
            log(f"Wykonywanie systemctl {action} {spec['unit']} (autostart pozostaje bez zmian)…")
        # RemainAfterExit can stay active after containers were manually stopped.
        effective_action = action
        if action == "start" and unit_info["active_state"] == "active":
            containers = list_containers(runner, include_stats=False)["groups"].get(app_id, [])
            if containers and not any(item["running"] for item in containers):
                effective_action = "restart"
        runner.run(["systemctl", effective_action, spec["unit"]], timeout=490, log=log)

        return {
            "app": app_id,
            "action": action,
            "autostart_preserved": unit_info["enabled"],
            "status": get_app_status(runner, app_id),
        }


def compose_fingerprint(runner: CommandRunner, compose_args: list[str], cwd: Path) -> str:
    """Hash resolved Compose config in memory without logging any secrets."""
    res = runner.run([*compose_args, "config", "--format", "json"], cwd=cwd, timeout=30)
    data = json.loads(res.stdout or "{}")
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()


def update_images(runner, cmd, sdir, updated_env, app_id, was_running, log):
    """Validate and pull before changing the active .env. Keep manual edits intact."""
    env_path = sdir / ".env"
    original = env_path.read_bytes()
    candidate = sdir / ".env.pending"
    atomic_write_text(candidate, updated_env)
    try:
        staged = [*cmd, "--env-file", str(candidate)]
        if log:
            log("2/4 Sprawdzanie konfiguracji i pobieranie obrazów…")
        fingerprint = compose_fingerprint(runner, staged, sdir)
        runner.run([*staged, "pull"], cwd=sdir, timeout=2400, log=log)
        verify_mount_guard(runner, app=app_id)
        if log:
            log("3/4 Ponowna kontrola dysku i plików konfiguracji…")
        if (env_path.read_bytes() != original or candidate.read_text() != updated_env
                or compose_fingerprint(runner, staged, sdir) != fingerprint):
            raise ConflictError("Konfiguracja zmieniła się podczas pobierania. Przerwano aktualizację.")
        candidate.replace(env_path)
    finally:
        candidate.unlink(missing_ok=True)
    if was_running:
        if log:
            log("4/4 Uruchamianie kontenerów i kontrola gotowości…")
        runner.run([*cmd, "up", "-d", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "240"],
                   cwd=sdir, timeout=360, log=log)
    elif log:
        log("Pobrano obrazy. Usługa pozostaje zatrzymana.")


def uninstall_app(
    runner: CommandRunner,
    app_id: str,
    *,
    mode: str = "keep_all",
    confirm_data_path: str = "",
    confirm_purge: bool = False,
    confirmed: bool = False,
    expected_uuid: str = "",
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """
    Uninstall an application. remove_app preserves data and portable recovery files.
    - keep_all (default): stop, disable autostart, remove containers & systemd unit; keep config & data.
    - keep_data: also remove stack config in /etc/server-manager/stacks/<app>; keep /srv/archive/<app>.
    - purge_all: also delete /srv/archive/<app>; requires exact confirm_data_path & confirm_purge=True.
    """
    if app_id not in APP_SPECS:
        raise ValidationError(f"Nieznana aplikacja: {app_id}")
    if mode == "remove_app" and confirmed is not True:
        raise SecurityError("Potwierdź usunięcie plików aplikacji.")
    if mode not in ("keep_all", "keep_data", "purge_all", "remove_app"):
        raise ValidationError("Nieznany tryb odinstalowania.")

    spec = APP_SPECS[app_id]
    cfg = load_config()
    mp = Path(cfg["storage"]["mount_point"])
    data_path = mp / app_id
    sdir = Path(cfg["apps"][app_id].get("compose_dir") or stack_dir_for(app_id))

    if mode == "purge_all":
        if not confirm_purge or confirm_data_path.rstrip("/") != str(data_path).rstrip("/"):
            raise SecurityError(
                f"Usunięcie danych wymaga jawnego potwierdzenia oraz dokładnego wpisania ścieżki „{data_path}”.",
                details={"expected_path": str(data_path)},
            )

    with operation_lock(app_id), operation_lock("storage"), operation_lock("docker"):
        if load_config() != cfg:
            raise ConflictError("Zmieniła się konfiguracja. Odśwież widok.")
        if sdir != stack_dir_for(app_id) or sdir.is_symlink():
            raise SecurityError("Nieznany katalog projektu. Przerwano odinstalowanie.")
        check_project_ownership(runner, app_id)
        if mode == "purge_all":
            if not cfg["apps"][app_id]["installed"] or not (sdir / "compose.yaml").is_file():
                raise SecurityError("Usuwanie danych dotyczy tylko zainstalowanych projektów wtyczki.")
            verify_mount_guard(runner, app=app_id, min_free_bytes=0)
            nested = runner.run(["findmnt", "-rn", "-o", "TARGET"], timeout=10).stdout.splitlines()
            if not nested or any(Path(t).is_relative_to(data_path) for t in nested):
                raise SecurityError("Nie można wykluczyć dodatkowych montowań w katalogu danych.")
        notify = log or (lambda message: None)
        unit_file = systemd_unit_path(app_id)
        if mode == "remove_app":
            notify("1/4 Weryfikacja projektu i zabezpieczenie plików odzyskiwania…")
            files = prepare_cleanup(runner,cfg,app_id,sdir,unit_file,confirm_data_path,expected_uuid)
            images = application_images(runner,app_id,sdir)
            notify("2/4 Zatrzymywanie usług i usuwanie kontenerów bez wolumenów…")
        # 1. Stop and disable systemd unit
        unit = spec["unit"]
        if log:
            log(f"Zatrzymywanie i wyłączanie jednostki {unit}…")
        runner.run(["systemctl", "stop", unit], timeout=120, log=log)
        runner.run(["systemctl", "disable", unit], timeout=30, log=log)

        # 2. Remove only containers belonging to this stack (never touch external containers/volumes)
        compose_file = sdir / "compose.yaml"
        if compose_file.is_file():
            runner.run(
                ["docker", "compose", "--project-directory", str(sdir), "--project-name", spec["project"], "-f", str(compose_file), "rm", "-s", "-f"],
                cwd=sdir,
                timeout=120,
                log=log,
            )

        if mode == "remove_app":
            check_project_ownership(runner,app_id,installing=True)
            if app_id == "seafile":
                remove_seafile_proxy(runner,cfg["apps"][app_id]["port"],notify)
        if unit_file.is_file():
            unit_file.unlink()
            runner.run(["systemctl", "daemon-reload"], timeout=20)

        removed_config = False
        skipped = []
        if mode == "remove_app":
            notify("3/4 Usuwanie lokalnych plików Compose, .env i nieużywanych obrazów aplikacji…")
            for path in files:
                path.unlink()
            if not any(sdir.iterdir()):
                sdir.rmdir()
            removed_config = True
            skipped = remove_images(runner,images,notify)
            notify(f"4/4 Zachowano biblioteki, bazy i dane odzyskiwania w {mp}.")
        if mode in ("keep_data", "purge_all") and sdir.is_dir():
            backup_file(sdir / "compose.yaml", get_backup_dir() / app_id, prefix="uninstall-")
            shutil.rmtree(sdir)
            removed_config = True

        removed_data = False
        if mode == "purge_all" and data_path.is_dir():
            verify_mount_guard(runner, app=app_id, min_free_bytes=0)
            from ..storage.manager import _active_containers_using_path
            if _active_containers_using_path(runner, data_path):
                raise ConflictError("Kontenery nadal używają katalogu danych.")
            if log:
                log(f"Usuwanie katalogu danych {data_path}…")
            shutil.rmtree(data_path)
            removed_data = True

        cfg["apps"][app_id]["installed"] = False
        cfg["apps"][app_id]["autostart"] = False
        save_config(cfg)
        if mode == "remove_app":
            verify_mount_guard(runner, app=app_id, min_free_bytes=0)
            sync_portable_manifest(cfg, mount_point=mp)

        return {
            "app": app_id,
            "mode": mode,
            "retained_images": skipped,
            "removed_config": removed_config,
            "removed_data": removed_data,
            "data_preserved": not removed_data,
            "data_path": str(data_path),
        }
