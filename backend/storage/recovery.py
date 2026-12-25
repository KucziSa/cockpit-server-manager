"""Recovery engine after Debian OS reinstallation with preserved /srv/archive data disk."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..immich.settings import check_cluster, public_settings
from ..core.config import load_config, portable_dir, read_json, save_config
from ..core.errors import AppError
from ..core.runner import CommandRunner
from .guard import verify_mount_guard
from .manager import inspect_data_directory

# Maps detected PostgreSQL major versions to compatible Immich postgres images
IMMICH_PG_COMPAT_IMAGES = {
    "19": "ghcr.io/immich-app/postgres:19-vectorchord1.5.0",
    "14": "ghcr.io/immich-app/postgres:14-vectorchord0.4.3-pgvectors0.2.0@sha256:bcf63357191b76a916ae5eb93464d65c07511da41e3bf7a8416db519b40b1c23",
    "15": "ghcr.io/immich-app/postgres:15-vectorchord0.4.3-pgvectors0.2.0",
    "16": "ghcr.io/immich-app/postgres:16-vectorchord0.4.3-pgvectors0.2.0",
}


def analyze_recovery_state(
    runner: CommandRunner,
    *,
    mount_point: str | Path | None = None,
) -> dict[str, Any]:
    """
    Inspect the mounted data disk and existing host services to build a safe recovery plan.
    Never overwrites existing databases or auto-upgrades incompatible DB versions.
    """
    cfg = load_config()
    mp = Path(mount_point or cfg["storage"]["mount_point"])
    guard = verify_mount_guard(runner, mount_point=mp, check_writable=False, raise_on_error=False)
    if not guard["ok"]:
        return {
            "ready": False,
            "state": "storage_unavailable",
            "guard": guard,
            "message": "Dysk danych nie jest zamontowany. Najpierw zamontuj dysk bez formatowania.",
            "apps": {},
        }

    scan = inspect_data_directory(mp)
    pdir = portable_dir(mp)
    manifest = scan.get("portable_manifest") or {}
    secrets_dir = pdir / "secrets"
    stacks_dir = pdir / "stacks"

    # Build Immich recovery plan
    immich_info = scan["immich"]
    hints = public_settings(mp, scan)
    immich_meta = {"version": hints["previous"]}
    immich_compose_backup = stacks_dir / "immich-compose.yaml"
    immich_pg_ver = immich_info.get("postgres_version", "")
    immich_plan: dict[str, Any] = {
        "data_found": immich_info["found"],
        "library_present": immich_info["library_present"],
        "postgres_present": immich_info["postgres_present"],
        "detected_pg_version": immich_pg_ver,
        "recorded_app_version": immich_meta.get("version", ""),
        "has_preserved_compose": immich_compose_backup.is_file(),
        "has_preserved_secrets": hints["has_password"],
        "recommended_pg_image": IMMICH_PG_COMPAT_IMAGES.get(immich_pg_ver, ""),
        "missing_requirements": [],
        "can_auto_recover": False,
    }
    if immich_info["found"]:
        if not immich_info["postgres_present"] or not immich_info["library_present"] or immich_info["legacy_upload_dir"]:
            immich_plan["missing_requirements"].append("Sprawdź katalog immich/library i dane PostgreSQL.")
        if immich_pg_ver not in ("14", "19"):
            immich_plan["missing_requirements"].append("Wersja PostgreSQL wymaga ręcznej weryfikacji.")
        else:
            try:
                check_cluster(mp, immich_pg_ver)
            except AppError as exc:
                immich_plan["missing_requirements"].append(exc.message)
        if immich_info["postgres_present"] and not immich_pg_ver:
            immich_plan["missing_requirements"].append("Nie można rozpoznać wersji bazy PostgreSQL (brak PG_VERSION).")
        if not hints["has_password"]:
            immich_plan["missing_requirements"].append("Brak zachowanego hasła DB_PASSWORD (podaj ręcznie w kreatorze).")
        if not immich_meta.get("version"):
            immich_plan["missing_requirements"].append("Brak zapisanej wersji Immich — wybierz zgodną wersję przed uruchomieniem.")
        elif (immich_pg_ver, immich_meta["version"].lstrip("v").split(".")[0]) not in {
                ("14", "2"), ("14", "3"), ("14", "4"), ("19", "4")}:
            immich_plan["missing_requirements"].append("Ta wersja Immich wymaga osobnego planu migracji bazy.")
        immich_plan["can_auto_recover"] = len(immich_plan["missing_requirements"]) == 0

    # Build Seafile + OnlyOffice recovery plan
    sf_info = scan["seafile"]
    sf_meta = (manifest.get("apps") or {}).get("seafile") or {}
    sf_secret_file = secrets_dir / "seafile.env"
    sf_compose_backup = stacks_dir / "seafile-compose.yaml"
    sf_plan: dict[str, Any] = {
        "data_found": sf_info["found"],
        "data_present": sf_info["data_present"],
        "mysql_present": sf_info["mysql_present"],
        "detected_mariadb_version": sf_info.get("mariadb_version", ""),
        "onlyoffice_present": sf_info["onlyoffice_present"],
        "detected_onlyoffice_pg_version": sf_info.get("onlyoffice_postgres_version", ""),
        "seahub_settings_present": sf_info["seahub_settings_present"],
        "recorded_app_version": sf_meta.get("version", ""),
        "recorded_onlyoffice_version": sf_meta.get("onlyoffice_version", ""),
        "has_preserved_compose": sf_compose_backup.is_file(),
        "has_preserved_secrets": sf_secret_file.is_file(),
        "missing_requirements": [],
        "can_auto_recover": False,
    }
    if sf_info["found"]:
        from ..seafile.manager import load_seafile_versions
        versions = load_seafile_versions()
        if (not sf_info["data_present"] or not sf_info["mysql_present"] or not sf_info["seahub_settings_present"]
                or not sf_info["mariadb_version"].startswith(versions["mariadb_image"].split(":")[1] + ".")
                or sf_info["onlyoffice_postgres_version"] != versions["onlyoffice_postgres_image"].split(":")[1]
                or sf_meta.get("version") != versions["default_version"]
                or sf_meta.get("onlyoffice_version") != versions["onlyoffice_version"]):
            sf_plan["missing_requirements"].append("Sprawdź kompletność danych i zgodność wersji baz oraz aplikacji.")
        if not sf_secret_file.is_file():
            sf_plan["missing_requirements"].append(
                "Brak zachowanego pliku sekretów Seafile (MYSQL_ROOT_PASSWORD, MYSQL_PASSWORD, JWT) — podaj je ręcznie."
            )
        sf_plan["can_auto_recover"] = len(sf_plan["missing_requirements"]) == 0

    return {
        "ready": True,
        "mount_point": str(mp),
        "uuid": guard["mount"].get("uuid", ""),
        "portable_config_found": scan["portable_config_found"],
        "portable_updated_at": manifest.get("updated_at") if isinstance(manifest, dict) else None,
        "apps": {
            "immich": immich_plan,
            "seafile": sf_plan,
        },
        "modules_available": {
            "dashboard": bool(manifest.get("dashboard")) if isinstance(manifest, dict) else False,
            "samba": bool(manifest.get("samba")) if isinstance(manifest, dict) else False,
            "tailscale": bool(manifest.get("tailscale")) if isinstance(manifest, dict) else False,
        },
        "warning": (
            "W trybie odzyskiwania najpierw odtwarzane są wersje zgodne z istniejącą bazą danych. "
            "Aktualizację do najnowszej wersji wykonaj dopiero po potwierdzeniu poprawnego działania odzyskanych danych."
        ),
    }


def restore_portable_settings(
    runner: CommandRunner,
    *,
    restore_dashboard: bool = True,
    restore_samba_meta: bool = True,
    restore_tailscale_meta: bool = True,
) -> dict[str, Any]:
    """Restore non-destructive plugin settings from /srv/archive/.server-manager/manifest.json."""
    guard = verify_mount_guard(runner, check_writable=False)
    mp = Path(guard["mount_point"])
    manifest_path = portable_dir(mp) / "manifest.json"
    manifest = read_json(manifest_path)
    if not isinstance(manifest, dict):
        raise AppError(
            "Brak poprawnego pliku konfiguracji przenośnej manifest.json na dysku danych.",
            code="NOT_FOUND",
        )
    cfg = load_config()
    restored: list[str] = []
    if restore_dashboard and isinstance(manifest.get("dashboard"), dict):
        cfg["dashboard"] = manifest["dashboard"]
        restored.append("dashboard")
    if restore_samba_meta and isinstance(manifest.get("samba"), dict):
        cfg["samba"] = manifest["samba"]
        restored.append("samba")
    if restore_tailscale_meta and isinstance(manifest.get("tailscale"), dict):
        cfg["tailscale"] = manifest["tailscale"]
        restored.append("tailscale")
    cfg["storage"]["mount_point"] = str(mp)
    if guard["mount"].get("uuid"):
        cfg["storage"]["expected_uuid"] = guard["mount"]["uuid"]
    save_config(cfg)
    return {"restored": restored, "mount_point": str(mp)}
