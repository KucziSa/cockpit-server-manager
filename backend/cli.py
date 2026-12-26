#!/usr/bin/python3
"""Unified CLI entrypoint invoked by Cockpit via cockpit.spawn(['/usr/bin/python3', cli.py, ...])."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
from typing import Any

# Ensure `backend` package is importable regardless of working directory
BACKEND_PARENT = str(Path(__file__).resolve().parents[1])
if BACKEND_PARENT not in sys.path:
    sys.path.insert(0, BACKEND_PARENT)

from backend.ssh.manager import manage as manage_ssh, package_action as ssh_package
from backend.apps.existing import update_existing
from backend.apps.manager import control_app, get_app_status, list_apps_status, set_app_autostart, uninstall_app
from backend.backup.manager import (
    check_updates_summary,
    export_configuration,
    import_configuration,
    list_backups,
    run_streaming_backup,
    update_all_apps,
)
from backend.core.config import load_config
from backend.core.errors import AppError, ValidationError
from backend.core.jobs import JobReporter, list_jobs, read_job, run_worker, submit_job
from backend.core.locks import operation_lock
from backend.core.runner import CommandRunner
from backend.core.wizard import detect_wizard_state, run_doctor, update_wizard_progress
from backend.docker.manager import (
    container_action,
    container_details,
    container_logs,
    get_docker_status,
    install_docker, ensure_docker,
    list_containers,
)
from backend.immich.manager import check_latest_immich_version, detect_hwaccel, install_immich, update_immich
from backend.nginx.manager import get_dashboard_status, install_dashboard, save_dashboard_config
from backend.samba.manager import (
    control_samba,
    delete_samba_share,
    get_samba_status,
    install_samba,
    manage_samba_user,
    save_samba_share,
)
from backend.seafile.manager import diagnose_onlyoffice_integration, install_seafile, update_seafile
from backend.storage.detector import detect_storage
from backend.storage.guard import system_option, verify_mount_guard
from backend.storage.manager import select_system_disk, mount_existing_partition, prepare_new_disk, probe_device_readonly, unmount_partition
from backend.storage.recovery import analyze_recovery_state, restore_portable_settings
from backend.system import power
from backend.system.manager import (
    get_boot_mode,
    get_power_button_config,
    get_system_overview,
    set_boot_mode,
    set_power_button_config,
    system_power_action,
)
from backend.tailscale.manager import (
    control_tailscale,
    get_tailscale_status,
    initiate_tailscale_login,
    install_tailscale,
    remove_serve_service,
    save_serve_service,
    update_tailscale,
)

MAX_STDIN_BYTES = 1_048_576


def read_stdin_json() -> dict[str, Any]:
    if sys.stdin.isatty():
        return {}
    raw = sys.stdin.read(MAX_STDIN_BYTES + 1)
    if len(raw) > MAX_STDIN_BYTES:
        raise ValidationError("Przekroczono maksymalny rozmiar danych wejściowych (1 MiB).")
    if not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValidationError("Nieprawidłowy format JSON danych wejściowych.") from exc
    if not isinstance(parsed, dict):
        raise ValidationError("Dane wejściowe muszą być obiektem JSON.")
    return parsed


def install_application(runner, module, payload, log):
    if module == "immich":
        return install_immich(
            runner,
            port=int(payload.get("port", 2283)),
            version=str(payload.get("version", "")),
            hwaccel=str(payload.get("hwaccel", "auto")),
            autostart=bool(payload.get("autostart", True)),
            recovery_mode=bool(payload.get("recovery_mode", False)),
            db_password=str(payload.get("db_password", "")),
            db_username=str(payload.get("db_username", "")),
            db_name=str(payload.get("db_name", "")),
            log=log,
        )
    if module == "seafile":
        return install_seafile(
            runner,
            port=int(payload.get("port", 8080)),
            admin_email=str(payload.get("admin_email", "admin@local.lan")),
            admin_password=str(payload.get("admin_password", "")),
            public_host=str(payload.get("public_host", "")),
            tailscale_dns=str(payload.get("tailscale_dns", "")),
            tailscale_https_port=int(payload.get("tailscale_https_port", 8443)),
            autostart=bool(payload.get("autostart", True)),
            recovery_mode=bool(payload.get("recovery_mode", False)),
            secrets_override=payload.get("secrets_override"),
            recovery_versions=payload.get("recovery_versions"),
            log=log,
        )


def execute_async_job(
    runner: CommandRunner,
    module: str,
    action: str,
    reporter: JobReporter,
    payload: dict[str, Any],
) -> Any:
    """Dispatch long-running job inside detached systemd-run worker."""
    log = reporter.log
    if module == "nginx" and action == "install":
        return install_dashboard(runner, payload, log)
    if module == "ssh" and action in ("install", "update"):
        return ssh_package(runner, action, log)
    if module == "docker" and action == "install":
        return install_docker(runner, log=log)
    if module in ("immich", "seafile") and action == "install":
        guard = verify_mount_guard(runner, app=module, min_free_bytes=3 * 1024**3)
        if "storage_uuid" in payload and (guard["mount"]["uuid"] != payload["storage_uuid"]
                or str(Path(guard["mount_point"])/module) != payload.get("data_path")):
            raise ValidationError("Zmieniono dysk po otwarciu formularza. Sprawdź lokalizację ponownie.")
        if module == "seafile" and not runner.which("nginx"):
            raise AppError("Najpierw wybierz Zainstaluj nginx i stronę w sekcji Strona startowa nginx.")
        ensure_docker(runner, log)
        with operation_lock("storage"):
            current = verify_mount_guard(runner, app=module, min_free_bytes=3 * 1024**3)
            if (current["mount"]["uuid"] != guard["mount"]["uuid"]
                    or current["mount_point"] != guard["mount_point"]):
                raise ValidationError("Zmieniono dysk podczas przygotowywania Dockera. Odśwież formularz.")
            return install_application(runner, module, payload, log)
    if module in ("immich", "seafile") and action == "update" and payload.get("existing") is True:
        if payload.get("confirmed") is not True:
            raise ValidationError("Potwierdź aktualizację istniejącego projektu.")
        return update_existing(runner, module, log=log)
    if module == "immich" and action == "repair-ml":
        from backend.immich.ml import repair_ml
        return repair_ml(runner, payload, log)
    if module == "immich" and action in ("migrate-v4", "migrate-pg19"):
        from backend.immich.migration import migrate
        return migrate(runner, action, payload, log)
    if module == "immich" and action == "update":
        return update_immich(runner, target_version=str(payload.get("version", "")), log=log)
    if module == "seafile" and action == "update":
        return update_seafile(
            runner,
            seafile_version=str(payload.get("seafile_version", "")),
            onlyoffice_version=str(payload.get("onlyoffice_version", "")),
            log=log,
        )
    if module == "apps" and action in ("start", "stop", "restart"):
        return control_app(runner, str(payload["app"]), action, log=log)
    if module == "apps" and action == "uninstall":
        return uninstall_app(
            runner,
            str(payload["app"]),
            mode=str(payload.get("mode", "keep_all")),
            confirm_data_path=str(payload.get("confirm_data_path", "")),
            confirm_purge=payload.get("confirm_purge") is True,
            confirmed=payload.get("confirmed") is True,
            expected_uuid=str(payload.get("uuid","")),
            log=log,
        )
    if module == "samba" and action == "install":
        return install_samba(runner, log=log)
    if module == "tailscale" and action == "install":
        return install_tailscale(runner, log=log)
    if module == "tailscale" and action == "update":
        return update_tailscale(runner, log=log)
    if module == "backup" and action == "run":
        return run_streaming_backup(
            runner,
            target_dir=str(payload["target_dir"]),
            scope=str(payload.get("scope", "config_and_db")),
            log=log,
        )
    if module == "backup" and action == "update-all":
        names = payload.get("existing", [])
        if not isinstance(names, list) or any(x not in ("immich", "seafile") for x in names) or (names and payload.get("confirmed") is not True):
            raise ValidationError("Potwierdź listę projektów do aktualizacji.")
        return update_all_apps(runner, existing=names, log=log)
    raise ValidationError(f"Nieznane zadanie asynchroniczne: {module}.{action}")


def dispatch(
    argv: list[str],
    payload: dict[str, Any] | None = None,
    runner: CommandRunner | None = None,
) -> dict[str, Any]:
    """Main command dispatcher returning the structured response data."""
    r = runner or CommandRunner()
    data = payload if payload is not None else {}
    if len(argv) < 2:
        raise ValidationError("Użycie: cli.py <module> <action> [args...]")
    module, action, *rest = argv

    # Overview (composite fast summary)
    if module == "overview" and action == "summary":
        return {
            "system": get_system_overview(r),
            "guard": verify_mount_guard(r, check_writable=False, raise_on_error=False),
            "docker": get_docker_status(r),
            "apps": list_apps_status(r),
            "tailscale": get_tailscale_status(r),
            "samba": get_samba_status(r)["service"],
            "jobs": list_jobs(limit=10),
        }

    if module == "installation" and action in ("generate", "desktop"):
        from backend.core.bundle import generate, prepare
        return generate(data) if action == "generate" else prepare(data)

    # Wizard
    if module == "wizard":
        if action == "detect":
            return detect_wizard_state(r)
        if action == "progress":
            return update_wizard_progress(data)

    # Storage & Recovery
    if module == "storage":
        if action == "location":
            return {"mount_point":load_config()["storage"]["mount_point"]}
        if action == "select-system":
            return select_system_disk(r, data)
        if action == "list":
            return {
                "system_disk": system_option(r),
                **detect_storage(r, include_smart=bool(data.get("include_smart", True))),
                "guard": verify_mount_guard(r, check_writable=False, raise_on_error=False),
            }
        if action == "space-limits":
            from backend.storage.guard import save_space_limits
            return save_space_limits(data)
        if action == "verify-guard":
            app = None
            if "--app" in rest:
                idx = rest.index("--app")
                if idx + 1 < len(rest):
                    app = rest[idx + 1]
            return verify_mount_guard(r, app=app or data.get("app"))
        if action == "probe":
            return probe_device_readonly(r, str(data.get("device_path", "")), fstype=str(data.get("fstype", "")))
        if action == "mount":
            return mount_existing_partition(
                r,
                device_path=str(data.get("device_path", "")),
                mount_point=str(data.get("mount_point", "/srv/archive")),
                expected_uuid=str(data.get("expected_uuid", "")),
                persist_fstab=bool(data.get("persist_fstab", True)),
                set_as_data_disk=bool(data.get("set_as_data_disk", True)),
            )
        if action == "unmount":
            return unmount_partition(
                r,
                mount_point=str(data.get("mount_point", "/srv/archive")),
                remove_from_fstab=bool(data.get("remove_from_fstab", False)),
            )
        if action == "prepare":
            return prepare_new_disk(
                r,
                device_path=str(data.get("device_path", "")),
                filesystem=str(data.get("filesystem", "ext4")),
                label=str(data.get("label", "archive")),
                create_gpt_partition=bool(data.get("create_gpt_partition", True)),
                confirm_device=str(data.get("confirm_device", "")),
                acknowledge_data_loss=data.get("acknowledge_data_loss") is True,
            )
        if action == "recovery-analyze":
            return analyze_recovery_state(r)
        if action == "recovery-restore-settings":
            return restore_portable_settings(
                r,
                restore_dashboard=bool(data.get("dashboard", True)),
                restore_samba_meta=bool(data.get("samba", True)),
                restore_tailscale_meta=bool(data.get("tailscale", True)),
            )

    # Docker
    if module == "docker":
        if action == "status":
            return get_docker_status(r)
        if action == "containers":
            return list_containers(r, include_stats=bool(data.get("include_stats", True)))
        if action == "install":
            return submit_job(r, group="apt", module="docker", action="install", payload=data)
        if action in ("start", "stop", "restart"):
            return container_action(r, str(data.get("name", "")), action)
        if action == "logs":
            return container_logs(r, str(data.get("name", "")), tail=int(data.get("tail", 200)))
        if action == "details":
            return container_details(r, str(data.get("name", "")))

    if module in ("immich", "seafile") and action == "verify-update":
        return update_existing(r, module, preview=True)

    # Apps (unified)
    if module == "apps":
        if action == "private-export":
            from backend.immich.settings import private_export
            return private_export(r, data)
        if action == "list":
            return {"apps": list_apps_status(r), "system_disk": system_option(r), "immich_hwaccel": detect_hwaccel()}
        if action == "status":
            return get_app_status(r, str(data.get("app") or (rest[0] if rest else "")))
        if action == "autostart":
            return set_app_autostart(r, str(data.get("app", "")), bool(data.get("enabled", False)))
        if action in ("start", "stop", "restart"):
            app_id = str(data.get("app", ""))
            return submit_job(r, group=app_id, module="apps", action=action, payload=data)
        if action == "uninstall":
            app_id = str(data.get("app", ""))
            return submit_job(r, group=app_id, module="apps", action="uninstall", payload=data)

    # Immich
    if module == "immich":
        if action == "repair-ml":
            if data.get("confirmed") is not True or not data.get("uuid"):
                raise ValidationError("Potwierdź naprawę Machine Learning i sprawdź dysk danych.")
            return submit_job(r, group="immich", module="immich", action=action, payload=data)
        if action == "migration-plan":
            from backend.immich.migration import plan
            return plan(r, data.get("action"))
        if action in ("migrate-v4","migrate-pg19"):
            if data.get("confirmed") is not True or not data.get("uuid") or not data.get("version"):
                raise ValidationError("Sprawdź i potwierdź plan migracji.")
            return submit_job(r, group="immich", module="immich", action=action, payload=data)
        if action == "check-version":
            return check_latest_immich_version()
        if action == "hwaccel":
            return detect_hwaccel()
        if action == "install":
            return submit_job(r, group="immich", module="immich", action="install", payload=data)
        if action == "update":
            return submit_job(r, group="immich", module="immich", action="update", payload=data)

    # Seafile + OnlyOffice
    if module == "seafile":
        if action == "install":
            return submit_job(r, group="seafile", module="seafile", action="install", payload=data)
        if action == "update":
            return submit_job(r, group="seafile", module="seafile", action="update", payload=data)
        if action == "diagnose-onlyoffice":
            return diagnose_onlyoffice_integration(r)

    # Samba
    if module == "samba":
        if action == "status":
            return get_samba_status(r)
        if action == "install":
            return submit_job(r, group="apt", module="samba", action="install", payload=data)
        if action in ("start", "stop", "restart", "autostart-on", "autostart-off"):
            return control_samba(r, action)
        if action == "user":
            return manage_samba_user(r, str(data.get("operation", "")), data)
        if action == "share-save":
            return save_samba_share(r, data)
        if action == "share-delete":
            return delete_samba_share(r, str(data.get("name", "")))
        if action == "logs":
            res = r.run(["journalctl", "-u", "smbd.service", "-n", "150", "--no-pager"], timeout=15, merge_stderr=True, check=False)
            return {"logs": res.stdout}

    # Tailscale
    if module == "tailscale":
        if action == "status":
            return get_tailscale_status(r)
        if action == "install":
            return submit_job(r, group="apt", module="tailscale", action="install", payload=data)
        if action == "update":
            return submit_job(r, group="apt", module="tailscale", action="update", payload=data)
        if action in ("start", "stop", "restart", "autostart-on", "autostart-off", "logout"):
            return control_tailscale(r, action)
        if action == "login":
            return initiate_tailscale_login(r)
        if action == "serve-save":
            return save_serve_service(r, data)
        if action == "serve-remove":
            return remove_serve_service(r, data)
        if action == "netcheck":
            res = r.run(["tailscale", "netcheck"], timeout=20, merge_stderr=True, check=False)
            return {"output": res.stdout}
        if action == "logs":
            res = r.run(["journalctl", "-u", "tailscaled.service", "-n", "150", "--no-pager"], timeout=15, merge_stderr=True, check=False)
            return {"logs": res.stdout}

    if module == "ssh":
        if action in ("install", "update"):
            return submit_job(r, group="apt", module="ssh", action=action)
        if action == "rollback" and rest:
            data = {"id": rest[0]}
        return manage_ssh(r, action, data)

    # Nginx dashboard
    if module == "nginx":
        if action == "install":
            return submit_job(r, group="apt", module="nginx", action="install", payload=data)
        if action == "sync":
            from backend.nginx.registry import sync_registry
            from backend.nginx.manager import DASHBOARD_WEBROOT
            return sync_registry(r, DASHBOARD_WEBROOT)
        if action == "status":
            return get_dashboard_status(r)
        if action == "save":
            return save_dashboard_config(r, data)

    if module == "power":
        if action == "status":
            return power.show(r)
        if action in ("schedule", "wol"):
            return power.save(r, action, data)
        if action == "tick":
            return power.tick(r)
        if action == "uninstall":
            return power.uninstall()

    # System
    if module == "system":
        if action == "overview":
            return get_system_overview(r)
        if action == "boot-get":
            return get_boot_mode(r)
        if action == "boot-set":
            return set_boot_mode(r, mode=str(data.get("mode", "")), scope=str(data.get("scope", "default")))
        if action == "power-get":
            return get_power_button_config(r)
        if action == "power-set":
            return set_power_button_config(r, str(data.get("action", "")))
        if action in ("reboot", "poweroff"):
            return system_power_action(r, action, confirmed=data.get("confirmed") is True)

    # Backup & Updates
    if module == "backup":
        if action == "export-config":
            return export_configuration()
        if action == "import-config":
            return import_configuration(data)
        if action == "list":
            return {"backups": list_backups(data.get("target_dir"))}
        if action == "run":
            return submit_job(r, group="backup", module="backup", action="run", payload=data)
        if action == "updates-check":
            return check_updates_summary(r)
        if action == "update-all":
            return submit_job(r, group="updates", module="backup", action="update-all", payload=data)

    # Diagnostics
    if module == "diagnostics":
        if action == "doctor":
            return run_doctor(r)

    # Jobs
    if module == "jobs":
        if action == "list":
            return {"jobs": list_jobs(limit=int(data.get("limit", 30)))}
        if action == "get":
            jid = rest[0] if rest else str(data.get("job_id", ""))
            return read_job(jid)
        if action == "worker" and rest:
            return run_worker(rest[0], lambda m, a, rep, p: execute_async_job(r, m, a, rep, p))

    raise ValidationError(f"Nieznane polecenie: {module} {action}")


def main(argv: list[str] | None = None) -> int:
    os.umask(0o077)
    args = sys.argv[1:] if argv is None else argv
    module = args[0] if len(args) >= 1 else ""
    action = args[1] if len(args) >= 2 else ""
    try:
        payload = read_stdin_json()
        result = dispatch(args, payload=payload)
        envelope = {
            "ok": True,
            "module": module,
            "action": action,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "data": result,
        }
        print(json.dumps(envelope, ensure_ascii=False))
        return 0
    except AppError as exc:
        envelope = {"ok": False, "error": exc.to_dict()}
        print(json.dumps(envelope, ensure_ascii=False))
        return 1
    except Exception as exc:
        envelope = {
            "ok": False,
            "error": {"code": "UNEXPECTED_ERROR", "message": str(exc)},
        }
        print(json.dumps(envelope, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
