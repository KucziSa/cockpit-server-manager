"""Immich installation, hardware acceleration detection, safe updates, and import."""
from __future__ import annotations

import json
import re
from pathlib import Path
import time
from typing import Any, Callable
import urllib.request

from .settings import check_cluster, credentials, database_release, recovered_version, saved_settings, tag, verify_connection
from ..apps.manager import (
    update_images,
    get_app_status,
    install_systemd_unit,
    stack_dir_for,
)
from ..core.config import get_backup_dir, get_plugin_root, load_config, portable_dir, save_config, sync_portable_manifest
from ..core.errors import AppError, ConflictError
from ..core.files import atomic_write_text, backup_file, ensure_dir, generate_secret, parse_dotenv, render_dotenv
from ..core.locations import default_locations
from ..core.locks import operation_lock
from ..core.runner import CommandRunner
from ..core.validation import validate_port, validate_version_tag
from ..docker.manager import check_project_ownership
from ..storage.guard import verify_mount_guard
from ..storage.manager import ensure_archive_directories, inspect_data_directory


def load_immich_versions() -> dict[str, Any]:
    path = get_plugin_root() / "stacks" / "immich" / "versions.json"
    return json.loads(path.read_text(encoding="utf-8"))


def detect_hwaccel() -> dict[str, Any]:
    """Detect Intel QuickSync / VAAPI device nodes (/dev/dri/renderD128)."""
    dri = Path("/dev/dri")
    render_nodes = sorted(str(p) for p in dri.glob("renderD*")) if dri.is_dir() else []
    return {
        "available": len(render_nodes) > 0,
        "render_nodes": render_nodes,
        "recommended": "vaapi" if render_nodes else "none",
    }


def check_latest_immich_version(*, timeout: int = 8) -> dict[str, Any]:
    """Query official Immich GitHub release tag (graceful offline fallback)."""
    meta = load_immich_versions()
    default_ver = meta["default_version"]
    try:
        req = urllib.request.Request(
            meta["github_release_api"],
            headers={"User-Agent": "server-manager-cockpit/1.0", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        tag = str(data.get("tag_name") or "").strip()
        if tag:
            validate_version_tag(tag)
            return {
                "latest": tag,
                "source": "github",
                "release_url": data.get("html_url", ""),
                "published_at": data.get("published_at", ""),
            }
    except Exception as exc:
        return {"latest": default_ver, "source": "pinned_fallback", "note": str(exc)}
    return {"latest": default_ver, "source": "pinned_fallback"}


def same_series(current, *, timeout=8):
    """Only consider full, stable release tags within the configured major."""
    current = tag(current)
    major = current.split(".")[0]
    def parts(value):
        return tuple(map(int,value[1:].split(".")))
    try:
        url = load_immich_versions()["github_release_api"].removesuffix("/latest")+"?per_page=100"
        req = urllib.request.Request(url,headers={"User-Agent":"server-manager-cockpit"})
        with urllib.request.urlopen(req,timeout=timeout) as response:
            candidates = [row["tag_name"] for row in json.load(response)
                          if not row.get("prerelease") and not row.get("draft")
                          and re.fullmatch(major+r"\.[0-9]+\.[0-9]+",row.get("tag_name",""))]
        if candidates:
            return dict(latest=max([current,*candidates],key=parts),source="github")
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        pass
    return dict(latest=current,source="unverified")


def install_immich(
    runner: CommandRunner,
    *,
    port: int = 2283,
    version: str = "",
    hwaccel: str = "auto",
    autostart: bool = True,
    recovery_mode: bool = False,
    db_password: str = "",
    db_username: str = "",
    db_name: str = "",
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """
    Install or recover Immich with full Mount Guard protection, pinned versions,
    dedicated systemd unit, and portable metadata backup.
    """
    validated_port = validate_port(port, "port Immich")
    meta = load_immich_versions()

    with operation_lock("immich"), operation_lock("storage"):
        if log:
            log("1/7 Weryfikacja dysku danych (Mount Guard)…")
        guard = verify_mount_guard(runner, app="immich", min_free_bytes=meta["min_free_gb"] * (1024**3))
        mp = Path(guard["mount_point"])
        check_project_ownership(runner, "immich", installing=True)
        scan = inspect_data_directory(mp)

        # Prevent accidental overwrite of existing Immich DB unless explicitly in recovery_mode
        if scan["immich"]["found"] and not recovery_mode:
            raise ConflictError(
                "Wykryto istniejące dane Immich na dysku danych. Użyj trybu „Odzyskaj istniejącą instalację”, aby nie nadpisać bazy danych.",
                details={"immich_scan": scan["immich"]},
                remediation="Przejdź do Konfiguratora → Odzyskiwanie po reinstalacji Debiana.",
            )

        target_ver = validate_version_tag(version) if version else meta["default_version"]
        if not recovery_mode and target_ver != meta["default_version"]:
            raise ConflictError("Nowa instalacja wymaga wersji Immich zgodnej z przypiętym obrazem PostgreSQL.")
        if not recovery_mode and not version:
            latest = check_latest_immich_version()["latest"]
            def release(tag):
                if not re.fullmatch(r"v?\d+\.\d+\.\d+", tag):
                    return ()
                return tuple(map(int, tag.lstrip("v").split(".")))
            base, candidate = release(target_ver), release(latest)
            if candidate and candidate[:2] == base[:2] and candidate >= base:
                target_ver = latest
            elif log:
                log("Najnowsze wydanie wymaga weryfikacji stosu. Używam zgodnej wersji " + target_ver)
        pg_image = meta["postgres_image"]
        if recovery_mode:
            state = scan["immich"]
            _, private = saved_settings(mp, scan)
            # Compose requires an image tag even for a database-only start.
            # Only pull the app once the database has identified its release.
            target_ver = tag(version) if version else meta["default_version"]
            db_password = db_password or private.get("DB_PASSWORD", "")
            db_username = db_username or private.get("DB_USERNAME", "")
            db_name = db_name or private.get("DB_DATABASE_NAME", "")
            if state["postgres_version"] == "14" and target_ver.split(".")[0] in ("v2","v3","v4"):
                pg_image = meta["legacy_postgres_image"]
            elif (not state["postgres_present"] or state["postgres_version"] != meta["postgres_major"]
                  or target_ver.lstrip("v").split(".")[0] != meta["default_version"].lstrip("v").split(".")[0]):
                raise ConflictError("Nie potwierdzono zgodnej wersji PostgreSQL. Przywróć bazę przed odzyskaniem.")
            check_cluster(mp, state["postgres_version"])
            if not state["library_present"] or state["legacy_upload_dir"]:
                raise ConflictError("Brak biblioteki w immich/library. Sprawdź lokalizację zdjęć przed odzyskaniem.")

        if validated_port in (9090,16233,18080) or runner.run(
                ["ss", "-H", "-ltn", "sport", "=", f":{validated_port}"], timeout=10).stdout.strip():
            raise ConflictError(f"Port {validated_port} jest zajęty lub zarezerwowany. Wybierz inny port Immich.")
        db_username = db_username or "postgres"
        db_name = db_name or "immich"
        credentials(db_password, db_username, db_name, recovery_mode)
        final_db_pass = db_password or generate_secret(24)

        paths = default_locations(mp)
        env_entries = {
            "IMMICH_CACHE_LOCATION": paths["immich_cache"],
            "UPLOAD_LOCATION": paths["immich_library"],
            "DB_DATA_LOCATION": paths["immich_postgres"],
            "TZ": "Europe/Warsaw",
            "IMMICH_PORT": str(validated_port),
            "IMMICH_VERSION": "recovery-pending" if recovery_mode else target_ver,
            "IMMICH_REDIS_IMAGE": meta["redis_image"],
            "IMMICH_POSTGRES_IMAGE": pg_image,
            "DB_USERNAME": db_username,
            "DB_DATABASE_NAME": db_name,
            "DB_PASSWORD": final_db_pass,
        }
        env_text = render_dotenv(env_entries, header="Managed by server-manager (Immich)")
        if log:
            log(f"2/7 Przygotowanie katalogów danych w {mp}/immich/…")
        ensure_archive_directories(mp, app="immich")

        sdir = ensure_dir(stack_dir_for("immich"), mode=0o700)
        src_stack = get_plugin_root() / "stacks" / "immich"
        for name in (".env", "compose.yaml", "compose.hwaccel.yaml"):
            if (sdir / name).is_file():
                backup_file(sdir / name, get_backup_dir() / "immich", prefix="pre-install-")
        compose_dest = sdir / "compose.yaml"
        atomic_write_text(compose_dest, (src_stack / "compose.yaml").read_text(encoding="utf-8"), mode=0o600)

        compose_files = [compose_dest]
        hw_info = detect_hwaccel()
        use_hw = (hwaccel == "auto" and hw_info["available"]) or hwaccel in ("vaapi", "quicksync")
        if use_hw and hw_info["available"]:
            hw_dest = sdir / "compose.hwaccel.yaml"
            atomic_write_text(hw_dest, (src_stack / "compose.hwaccel.yaml").read_text(encoding="utf-8"), mode=0o600)
            compose_files.append(hw_dest)
        else:
            (sdir / "compose.hwaccel.yaml").unlink(missing_ok=True)

        atomic_write_text(sdir / ".env", env_text, mode=0o600)

        # Validate Compose configuration
        compose_cmd = ["docker", "compose", "--project-directory", str(sdir), "--project-name", "immich"]
        for cf in compose_files:
            compose_cmd += ["-f", str(cf)]
        if log:
            log("3/7 Walidacja pliku Docker Compose…")
        runner.run([*compose_cmd, "config", "-q"], cwd=sdir, timeout=30)

        if recovery_mode:
            if log:
                log("4/7 Sprawdzanie połączenia i historii wersji Immich w zachowanej bazie…")
            runner.run([*compose_cmd, "pull", "database"], cwd=sdir, timeout=1800, log=log)
            verify_mount_guard(runner, app="immich")
            runner.run([*compose_cmd, "up", "-d", "--no-deps", "--no-build", "--pull", "never",
                        "--wait", "--wait-timeout", "300", "database"], cwd=sdir, timeout=360, log=log)
            try:
                verify_connection(runner, state["postgres_version"])
                target_ver = database_release(runner, version, state["postgres_version"])
                verify_mount_guard(runner, app="immich")

                env_entries["IMMICH_VERSION"] = target_ver
                env_text = render_dotenv(env_entries, header="Managed by server-manager (Immich)")
                atomic_write_text(sdir / ".env", env_text, mode=0o600)
                if log:
                    log(f"Historia bazy potwierdza Immich {target_ver}. Pobieranie tej wersji…")
                runner.run([*compose_cmd, "pull", "immich-server", "immich-machine-learning", "redis"],
                           cwd=sdir, timeout=1800, log=log)
            except AppError:
                # The project was empty before this attempt. Keep the bind mount and
                # remove only the temporary DB container so the form can be retried.
                verify_mount_guard(runner, app="immich")
                check_project_ownership(runner, "immich")
                runner.run([*compose_cmd, "stop", "database"], cwd=sdir, timeout=150)
                runner.run([*compose_cmd, "rm", "-f", "database"], cwd=sdir, timeout=60)
                raise
        else:
            if log:
                log(f"4/7 Pobieranie obrazów Immich ({target_ver})…")
            runner.run([*compose_cmd, "pull"], cwd=sdir, timeout=1800, log=log)
        verify_mount_guard(runner, app="immich")

        if log:
            log("5/7 Instalacja dedykowanej jednostki systemd (server-manager-immich.service)…")
        install_systemd_unit(runner, "immich", stack_dir=sdir, mount_point=str(mp), compose_files=compose_files)
        runner.run(["systemctl", "enable" if autostart else "disable", "server-manager-immich.service"], timeout=20)

        if log:
            log("6/7 Uruchamianie stosu Immich…")
        verify_mount_guard(runner, app="immich")
        runner.run(["systemctl", "start", "server-manager-immich.service"], timeout=380, log=log)
        if "." not in target_ver:
            detected = get_app_status(runner, "immich").get("version", "")
            if re.fullmatch(r"v?[234]\.[0-9]+\.[0-9]+", detected) and tag(detected).startswith(target_ver+"."):
                target_ver = tag(detected)
                # Record the observed release in the manifest. Only the channel
                # tag is available locally for systemd's --pull never restart.


        # Persist config & portable recovery copies
        verify_mount_guard(runner, app="immich")
        cfg = load_config()
        cfg["apps"]["immich"].update(
            {
                "installed": True,
                "managed": True,
                "port": validated_port,
                "version": target_ver,
                "compose_dir": str(sdir),
                "hwaccel": "vaapi" if len(compose_files) > 1 else "none",
                "autostart": bool(autostart),
                "last_updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
        )
        save_config(cfg)
        sync_portable_manifest(cfg, mount_point=mp)
        ensure_dir(portable_dir(mp) / "secrets", mode=0o700)
        ensure_dir(portable_dir(mp) / "stacks", mode=0o700)
        atomic_write_text(portable_dir(mp) / "secrets" / "immich.env", env_text, mode=0o600)
        atomic_write_text(portable_dir(mp) / "stacks" / "immich-compose.yaml", compose_dest.read_text(encoding="utf-8"), mode=0o600)

        if log:
            log(f"7/7 Immich {target_ver} działa na porcie {validated_port}. W zakładce Immich pobierz prywatny ZIP. Zabezpiecz go razem z kopią bazy i zdjęć na osobnym nośniku.")
            if not recovery_mode:
                log("Otwórz Immich w zaufanej sieci i załóż konto administratora. Zachowaj jego e-mail oraz hasło oddzielnie.")
        return {"installed": True, "version": target_ver, "port": validated_port, "status": get_app_status(runner, "immich")}


def update_immich(
    runner: CommandRunner,
    *,
    target_version: str = "",
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """
    Safe 12-step Immich update:
    - verifies Mount Guard & free space,
    - checks current vs target version and major compatibility warnings,
    - backs up config, pulls new images, verifies fingerprint,
    - preserves stopped state and autostart setting.
    """
    with operation_lock("immich"), operation_lock("storage"):
        guard = verify_mount_guard(runner, app="immich", min_free_bytes=3 * (1024**3))
        check_project_ownership(runner, "immich")
        before = get_app_status(runner, "immich")
        was_running = before["runtime_state"] in ("running", "starting")
        was_autostart = before["autostart"]

        if before["runtime_state"] not in ("running", "stopped") or before["external"]:
            raise ConflictError("Najpierw sprawdź stan i pochodzenie wszystkich kontenerów aplikacji.")
        sdir = Path(before["compose_dir"])
        env_path = sdir / ".env"
        compose_path = sdir / "compose.yaml"
        if not env_path.is_file() or not compose_path.is_file():
            raise AppError("Brak zarządzanych plików Compose/.env Immich.", code="NOT_FOUND")

        env_data = parse_dotenv(env_path.read_text(encoding="utf-8"))
        current_ver = env_data.get("IMMICH_VERSION", "")
        if "." not in current_ver and before.get("version") and "." in before["version"]:
            current_ver = recovered_version(current_ver,before["version"])
        if target_version:
            new_ver = validate_version_tag(target_version)
        else:
            result = same_series(current_ver)
            if result["source"] == "unverified":
                raise ConflictError("Nie udało się potwierdzić wydania w tej serii. Spróbuj ponownie później.")
            new_ver = result["latest"]

        current = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", current_ver)
        target = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", new_ver)
        if not current and target and tag(current_ver) == "v"+target[1]:
            current = target
        if (not current or not target or current[1] != target[1]
                or tuple(map(int, target.groups())) < tuple(map(int, current.groups()))):
            raise ConflictError("Zmiana głównej wersji lub cofnięcie Immich wymaga planu migracji i kopii bazy.")
        if log:
            log(f"1/4 Aktualizacja Immich: {current_ver} → {new_ver}")
        backup_file(env_path, get_backup_dir() / "immich", prefix="pre-update-")
        backup_file(compose_path, get_backup_dir() / "immich", prefix="pre-update-")

        env_data["IMMICH_VERSION"] = new_ver
        updated_env = render_dotenv(env_data, header="Managed by server-manager (Immich)")

        compose_files = [compose_path]
        if (sdir / "compose.hwaccel.yaml").is_file():
            compose_files.append(sdir / "compose.hwaccel.yaml")
        cmd = ["docker", "compose", "--project-directory", str(sdir), "--project-name", "immich"]
        for cf in compose_files:
            cmd += ["-f", str(cf)]

        update_images(runner, cmd, sdir, updated_env, "immich", was_running, log)
        cfg = load_config()
        cfg["apps"]["immich"]["version"] = new_ver
        cfg["apps"]["immich"]["last_updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        save_config(cfg)
        mp = Path(guard["mount_point"])
        sync_portable_manifest(cfg, mount_point=mp)
        atomic_write_text(portable_dir(mp) / "secrets" / "immich.env", updated_env, mode=0o600)

        return {
            "updated": True,
            "previous_version": current_ver,
            "version": new_ver,
            "was_running": was_running,
            "autostart_preserved": was_autostart,
            "status": get_app_status(runner, "immich"),
        }
