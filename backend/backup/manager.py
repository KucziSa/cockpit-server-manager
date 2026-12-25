"""Backup and update orchestration designed for >100 GB datasets via streaming pipelines."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
import shutil
import tempfile
import time
from typing import Any, Callable

from ..apps.manager import APP_SPECS, app_container
from ..apps.existing import availability, update_existing
from ..docker.manager import list_containers
from ..core.config import get_backup_dir, load_config, save_config, sync_portable_manifest
from ..core.errors import AppError, ConflictError, ValidationError
from ..core.files import atomic_write_json, ensure_dir
from ..core.locks import operation_lock
from ..core.runner import CommandRunner
from ..core.validation import validate_abs_path
from ..immich.manager import check_latest_immich_version, same_series, update_immich
from ..seafile.manager import load_seafile_versions, update_seafile
from ..storage.guard import verify_mount_guard
from ..tailscale.manager import get_tailscale_status, update_tailscale


def export_configuration() -> dict[str, Any]:
    """Export sanitized portable plugin configuration (never exports plaintext DB passwords)."""
    cfg = load_config()
    return {
        "schema_version": cfg.get("schema_version", 1),
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "storage": cfg["storage"],
        "apps": cfg["apps"],
        "dashboard": cfg["dashboard"],
        "samba": cfg["samba"],
        "tailscale": cfg["tailscale"],
    }


def import_configuration(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and merge an imported plugin configuration snapshot."""
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValidationError("Nieprawidłowy format lub wersja schematu importowanej konfiguracji.")
    cfg = load_config()
    imported_sections: list[str] = []
    # Disk identity must be selected independently from an imported JSON file.
    for section in ("dashboard", "samba", "tailscale"):
        if isinstance(payload.get(section), dict):
            cfg[section] = payload[section]
            imported_sections.append(section)
    save_config(cfg)
    return {"imported": True, "sections": imported_sections}


def _sha256_file_streaming(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Compute SHA-256 checksum streaming 1 MiB at a time (constant RAM even for >100 GB files)."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while True:
            chunk = stream.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def run_streaming_backup(
    runner: CommandRunner,
    *,
    target_dir: str,
    scope: str = "config_and_db",
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """
    Create a streaming backup on a server-side directory (never buffered in RAM or browser):
    - scope='config': plugin configuration as JSON.
    - scope='config_and_db': config + logical SQL dumps (Immich Postgres, Seafile MariaDB, OnlyOffice Postgres).
    - scope='full': config + DB dumps + streaming tar archive of /srv/archive data.
    """
    if scope not in ("config", "config_and_db", "full"):
        raise ValidationError("Zakres kopii musi być: config, config_and_db lub full.")
    dest_root = validate_abs_path(target_dir, "katalog docelowy kopii")

    with operation_lock("backup"), operation_lock("storage"):
        cfg = load_config()
        mp = Path(cfg["storage"]["mount_point"]).resolve()
        if dest_root.resolve().is_relative_to(mp):
            raise ConflictError("Wybierz cel kopii poza katalogiem danych serwera.")
        if scope == "full":
            verify_mount_guard(runner, check_writable=False, min_free_bytes=0)
        dest_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        usage = shutil.disk_usage(dest_root)
        min_required = 2 * (1024**3) if scope == "full" else 256 * (1024**2)
        if usage.free < min_required:
            raise ConflictError(
                f"Za mało wolnego miejsca w {dest_root} ({usage.free // (1024**2)} MiB wolne)."
            )

        stamp = time.strftime("%Y%m%d-%H%M%S")
        bundle_dir = Path(tempfile.mkdtemp(prefix=f"server-manager-backup-{stamp}-", dir=dest_root))
        artifacts: list[dict[str, Any]] = []

        # 1. Config export
        if log:
            log("1/4 Zapis konfiguracji wtyczki…")
        cfg_file = bundle_dir / "config-export.json"
        atomic_write_json(cfg_file, export_configuration(), mode=0o600)
        artifacts.append({"name": cfg_file.name, "size": cfg_file.stat().st_size, "sha256": _sha256_file_streaming(cfg_file)})

        # 2. Logical database dumps (streamed directly to disk)
        if scope in ("config_and_db", "full"):
            if log:
                log("2/4 Wykonywanie spójnych zrzutów baz danych…")
            databases = [
                ("immich", "immich_postgres", "immich-postgres.sql", ["sh", "-ec", 'exec pg_dumpall -c -U "$POSTGRES_USER"']),
                ("seafile", "seafile-mysql", "seafile-mariadb.sql",
                 ["sh", "-ec", 'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"; exec mariadb-dump --single-transaction --all-databases -uroot']),
                ("seafile", "seafile-onlyoffice-postgres", "onlyoffice-postgres.sql",
                 ["sh", "-ec", 'exec pg_dumpall -c -U "$POSTGRES_USER"']),
            ]
            dumped = 0
            for app, container, filename, args in databases:
                state = runner.run(["docker", "inspect", "-f", "{{.State.Running}}", container], timeout=10, check=False)
                if state.returncode and not cfg["apps"][app]["installed"] and "no such" in state.stderr.lower():
                    continue
                if state.returncode or state.stdout.strip() != "true":
                    raise ConflictError(f"Baza {container} jest niedostępna. Nie potwierdzono kompletności kopii.")
                path = bundle_dir / filename
                runner.dump(["docker", "exec", container, *args], path)
                artifacts.append({"name": filename, "size": path.stat().st_size, "sha256": _sha256_file_streaming(path)})
                dumped += 1
            if not dumped:
                raise ConflictError("Nie znaleziono baz. Aby skopiować tylko konfigurację, wybierz ten zakres.")

        # 3. Streaming data archive for full backups (zero RAM buffering)
        if scope == "full":
            verify_mount_guard(runner, check_writable=False, min_free_bytes=0)
            if log:
                log(f"3/4 Strumieniowa archiwizacja danych {mp} (tar + gzip)…")
            archive_path = bundle_dir / "archive-data.tar.gz"
            runner.run(
                ["tar", "-czf", str(archive_path), "--exclude=./.server-manager/secrets",
                 "--exclude=./immich/postgres", "--exclude=./seafile/mysql",
                 "--exclude=./seafile/onlyoffice/postgres", "-C", str(mp), "."],
                timeout=43200,
                log=log,
            )
            # Integrity verification (streaming list check)
            runner.run(["gzip", "-t", str(archive_path)], timeout=21600)
            artifacts.append(
                {
                    "name": archive_path.name,
                    "size": archive_path.stat().st_size,
                    "sha256": _sha256_file_streaming(archive_path),
                    "verified": True,
                }
            )

        manifest = {
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "scope": scope,
            "bundle_dir": str(bundle_dir),
            "artifacts": artifacts,
        }
        atomic_write_json(bundle_dir / "backup-manifest.json", manifest, mode=0o600)
        if log:
            log(f"4/4 Kopia zapasowa ukończona i zweryfikowana: {bundle_dir}")
        return manifest


def list_backups(target_dir: str | None = None) -> list[dict[str, Any]]:
    root = Path(target_dir) if target_dir else get_backup_dir()
    if not root.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for sub in sorted(root.glob("server-manager-backup-*"), reverse=True):
        mpath = sub / "backup-manifest.json"
        if mpath.is_file():
            try:
                found.append(json.loads(mpath.read_text(encoding="utf-8")))
            except json.JSONDecodeError:
                pass
    return found


def check_updates_summary(runner: CommandRunner) -> dict[str, Any]:
    """Check installed vs available pinned/latest versions for Immich, Seafile, and Tailscale."""
    cfg = load_config()
    current = cfg["apps"]["immich"].get("version","")
    immich_latest = (same_series(current,timeout=5) if re.fullmatch(r"v?[234](?:\.[0-9]+\.[0-9]+)?",current)
                     else check_latest_immich_version(timeout=5))
    sf_meta = load_seafile_versions()
    ts = get_tailscale_status(runner)
    summary = {
        "immich": {
            "installed": cfg["apps"]["immich"].get("installed", False),
            "current": cfg["apps"]["immich"].get("version", ""),
            "available": immich_latest.get("latest", ""),
            "update_available": bool(
                cfg["apps"]["immich"].get("installed")
                and immich_latest.get("latest")
                and cfg["apps"]["immich"].get("version") != immich_latest.get("latest")
            ),
            "source": immich_latest.get("source", ""),
        },
        "seafile": {
            "installed": cfg["apps"]["seafile"].get("installed", False),
            "current": cfg["apps"]["seafile"].get("version", ""),
            "available": sf_meta["default_version"],
            "onlyoffice_current": cfg["apps"]["seafile"].get("onlyoffice_version", ""),
            "onlyoffice_available": sf_meta["onlyoffice_version"],
            "update_available": bool(
                cfg["apps"]["seafile"].get("installed")
                and (cfg["apps"]["seafile"].get("version") != sf_meta["default_version"]
                     or cfg["apps"]["seafile"].get("onlyoffice_version") != sf_meta["onlyoffice_version"])
            ),
        },
        "tailscale": {
            "installed": ts["installed"],
            "current": ts["version"],
        },
    }
    groups = list_containers(runner, include_stats=False)["groups"]
    for app, spec in APP_SPECS.items():
        containers = groups.get(app, [])
        external = any(not c["managed"] for c in containers)
        summary[app]["external"] = external
        if external:
            primary = app_container(containers, spec["primary_container"])
            summary[app].update(installed=True, update_available=False, current=primary.get("image_tag", ""),
                                existing=availability(app, containers),
                                storage_ok=verify_mount_guard(runner, app=app, check_writable=False,
                                                              raise_on_error=False)["ok"])
            if app == "seafile":
                summary[app]["onlyoffice_current"] = app_container(containers, "onlyoffice").get("image_tag", "")
    return summary


def update_all_apps(runner: CommandRunner, *, existing=(), log: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Safely update all installed apps sequentially in deterministic order."""
    cfg = load_config()
    results: dict[str, Any] = {}
    with operation_lock("updates"):
        for name, updater in (("immich", update_immich), ("seafile", update_seafile)):
            try:
                if name in existing:
                    results[name] = update_existing(runner, name, log=log)
                elif cfg["apps"][name].get("installed"):
                    results[name] = updater(runner, log=log)
            except Exception as exc:
                results[name] = {"updated": False, "error": str(exc)}
        ts = get_tailscale_status(runner)
        if ts["installed"]:
            try:
                results["tailscale"] = {"updated": True, "status": update_tailscale(runner, log=log)}
            except Exception as exc:
                results["tailscale"] = {"updated": False, "error": str(exc)}
    failures = [f"{app}: {info['error']}" for app, info in results.items() if info.get("error")]
    if failures:
        raise AppError("Nie wszystkie aktualizacje się udały. " + " | ".join(failures), code="UPDATE_PARTIAL")
    return {"results": results}
