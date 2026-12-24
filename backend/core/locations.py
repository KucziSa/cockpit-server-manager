"""Location defaults for the selected data disk. Overrides are reserved for migration."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .errors import ValidationError
from .validation import validate_abs_path

LOCATION_KEYS = (
    "immich_cache",
    "immich_library",
    "immich_postgres",
    "seafile_data",
    "seafile_mysql",
    "onlyoffice",
    "samba",
    "backup",
    "meta",
)

APP_LOCATION_KEYS: dict[str, tuple[str, ...]] = {
    "immich": ("immich_cache", "immich_library", "immich_postgres"),
    "seafile": ("seafile_data", "seafile_mysql", "onlyoffice"),
    "samba": ("samba",),
}

LOCATION_LABELS = {
    "immich_cache": "Pamięć podręczna Immich",
    "immich_library": "Biblioteka zdjęć Immich",
    "immich_postgres": "Baza PostgreSQL Immich",
    "seafile_data": "Dane Seafile",
    "seafile_mysql": "Baza MariaDB Seafile",
    "onlyoffice": "Dane OnlyOffice",
    "samba": "Udziały Samba",
    "backup": "Kopie zapasowe",
    "meta": "Metadane odzyskiwania (.server-manager)",
}

# Locations holding live databases: they must never be copied hot.
DATABASE_KEYS = ("immich_postgres", "seafile_mysql", "onlyoffice")


def normalize(path: str | Path) -> str:
    text = str(path)
    while len(text) > 1 and text.endswith("/"):
        text = text[:-1]
    return text


def is_under(path: str | Path, parent: str | Path) -> bool:
    p, q = normalize(path), normalize(parent)
    return p == q or p.startswith(q + "/")


def default_locations(root: str | Path, backup_default: str = "/var/backups/server-manager") -> dict[str, str]:
    r = normalize(root)
    return {
        "immich_cache": f"{r}/immich/cache",
        "immich_library": f"{r}/immich/library",
        "immich_postgres": f"{r}/immich/postgres",
        "seafile_data": f"{r}/seafile/data",
        "seafile_mysql": f"{r}/seafile/mysql",
        "onlyoffice": f"{r}/seafile/onlyoffice",
        "samba": "",
        "backup": backup_default,
        "meta": f"{r}/.server-manager",
    }


def resolve_locations(cfg: dict[str, Any]) -> dict[str, str]:
    """Return the effective path for every location key."""
    root = cfg["storage"]["mount_point"]
    resolved = default_locations(root)
    overrides = (cfg.get("locations") or {}).get("overrides") or {}
    for key in LOCATION_KEYS:
        value = overrides.get(key)
        if value:
            resolved[key] = normalize(value)
    return resolved


def app_location_paths(app: str, locations: dict[str, str]) -> list[tuple[str, str]]:
    return [(k, locations[k]) for k in APP_LOCATION_KEYS.get(app, ()) if locations.get(k)]


def validate_overrides(overrides: dict[str, Any]) -> dict[str, str]:
    """Validate user-supplied overrides; empty value resets a key to its default."""
    if not isinstance(overrides, dict):
        raise ValidationError("Lokalizacje muszą być obiektem klucz → ścieżka.")
    clean: dict[str, str] = {}
    for key, value in overrides.items():
        if key not in LOCATION_KEYS:
            raise ValidationError(f"Nieznany klucz lokalizacji: {key}")
        if value in (None, ""):
            continue
        clean[key] = normalize(validate_abs_path(value, LOCATION_LABELS[key], forbid_server_manager_meta=(key != "meta")))
    return clean


def check_no_overlap(resolved: dict[str, str]) -> None:
    """Different data locations must not be nested in each other (would corrupt data)."""
    items = [(k, v) for k, v in resolved.items() if v and k not in ("backup", "meta", "samba")]
    for i, (k1, p1) in enumerate(items):
        for k2, p2 in items[i + 1:]:
            if is_under(p1, p2) or is_under(p2, p1):
                raise ValidationError(
                    f"Lokalizacje „{LOCATION_LABELS[k1]}” ({p1}) i „{LOCATION_LABELS[k2]}” ({p2}) nie mogą się zawierać.",
                )
    backup = resolved.get("backup")
    if backup:
        for k, p in items:
            if is_under(backup, p):
                raise ValidationError(f"Kopie zapasowe ({backup}) nie mogą leżeć wewnątrz danych aplikacji ({p}).")
