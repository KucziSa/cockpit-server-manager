"""Configuration and portable server-manager metadata management."""
from __future__ import annotations

import os
from pathlib import Path
import time
from typing import Any

from .errors import SecurityError
from .files import atomic_write_json, ensure_dir, read_json

DEFAULT_DATA_MOUNT = "/srv/archive"


def get_config_dir() -> Path:
    return Path(os.environ.get("SERVER_MANAGER_CONFIG_DIR", "/etc/server-manager"))


def get_state_dir() -> Path:
    return Path(os.environ.get("SERVER_MANAGER_STATE_DIR", "/var/lib/server-manager"))


def get_backup_dir() -> Path:
    return Path(os.environ.get("SERVER_MANAGER_BACKUP_DIR", "/var/backups/server-manager"))


def get_plugin_root() -> Path:
    env = os.environ.get("SERVER_MANAGER_PLUGIN_ROOT")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2]


def default_config() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "storage": {
            "mount_point": DEFAULT_DATA_MOUNT,
            "expected_uuid": "",
            "expected_partuuid": "",
            "expected_fstype": "",
            "expected_label": "",
            "require_uuid_match": True,
            # "external": dane na osobnym, zamontowanym dysku (Mount Guard wymaga montowania);
            "mode": "external",
            "configured": False,
        },
        "locations": {"overrides": {}, "meta": {}},
        "space": {"warn": 80, "critical": 90, "block": 95},
        "wizard": {
            "completed": False,
            "skipped_steps": [],
            "completed_steps": [],
            "last_mode": None,
        },
        "apps": {
            "immich": {
                "installed": False,
                "managed": True,
                "port": 2283,
                "version": "",
                "compose_dir": "",
                "hwaccel": "none",
                "last_updated": None,
            },
            "seafile": {
                "installed": False,
                "managed": True,
                "port": 8080,
                "onlyoffice_port": 6233,
                "onlyoffice_mode": "subpath",
                "version": "",
                "onlyoffice_version": "",
                "compose_dir": "",
                "canonical_url": "",
                "tailscale_https_port": 8443,
                "last_updated": None,
            },
        },
        "dashboard": {
            "enabled": True,
            "port": 80,
            "server_name": "Domowy serwer",
            "title": "Wszystko u siebie.",
            "subtitle": "Twoje pliki, zdjęcia i narzędzia w jednym miejscu.",
            "logo_text": "S",
            "theme": "system",
            "remote_host": "",
            "remote_scheme": "https",
            "buttons": [
                {
                    "id": "seafile",
                    "name": "Seafile",
                    "category": "PLIKI I DOKUMENTY",
                    "description": "Przeglądaj pliki i edytuj dokumenty.",
                    "icon": "folder",
                    "auto_port": True,
                    "local_port": 8080,
                    "local_scheme": "http",
                    "local_path": "/",
                    "remote_url": "",
                    "visible": True,
                    "order": 1,
                },
                {
                    "id": "immich",
                    "name": "Immich",
                    "category": "ZDJĘCIA I WIDEO",
                    "description": "Wróć do zdjęć i filmów z telefonu.",
                    "icon": "photo",
                    "auto_port": True,
                    "local_port": 2283,
                    "local_scheme": "http",
                    "local_path": "/",
                    "remote_url": "",
                    "visible": True,
                    "order": 2,
                },
                {
                    "id": "cockpit",
                    "name": "Cockpit",
                    "category": "ZARZĄDZANIE",
                    "description": "Sprawdź stan serwera i zarządzaj usługami.",
                    "icon": "terminal",
                    "auto_port": True,
                    "local_port": 9090,
                    "local_scheme": "https",
                    "local_path": "/server-manager",
                    "remote_url": "",
                    "visible": True,
                    "order": 3,
                },
            ],
        },
        "samba": {
            "managed_shares": [],
            "user_roles": {},
        },
        "tailscale": {
            "managed_serve": [],
            "funnel_enabled": False,
        },
    }


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, val in override.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(val, dict):
            merged[key] = deep_merge(merged[key], val)
        else:
            merged[key] = val
    return merged


def load_config() -> dict[str, Any]:
    cfg_path = get_config_dir() / "config.json"
    saved = read_json(cfg_path, default={})
    if not isinstance(saved, dict):
        saved = {}
    return deep_merge(default_config(), saved)


def save_config(config: dict[str, Any]) -> Path:
    cfg_dir = ensure_dir(get_config_dir(), mode=0o700)
    cfg_path = cfg_dir / "config.json"
    atomic_write_json(cfg_path, config, mode=0o600)
    return cfg_path


def portable_dir(mount_point: str | Path | None = None) -> Path:
    if mount_point:
        return Path(mount_point) / ".server-manager"
    cfg = load_config()
    return Path(cfg["storage"]["mount_point"]) / ".server-manager"


def sync_portable_manifest(
    config: dict[str, Any],
    *,
    mount_point: str | Path | None = None,
    extra: dict[str, Any] | None = None,
) -> Path:
    """Persist portable recovery metadata onto the mounted data disk (.server-manager/)."""
    root = Path(mount_point or config["storage"]["mount_point"])
    pdir = portable_dir(root)
    for path in (pdir, pdir / "stacks", pdir / "secrets", pdir / "manifest.json"):
        if path.is_symlink() or (path.exists() and path.stat().st_dev != root.stat().st_dev):
            raise SecurityError("Katalog przenośnej konfiguracji wychodzi poza dysk danych.")
    ensure_dir(pdir, mode=0o700)
    ensure_dir(pdir / "stacks", mode=0o700)
    ensure_dir(pdir / "secrets", mode=0o700)
    manifest_path = pdir / "manifest.json"
    current = read_json(manifest_path, default={}) or {}
    # Restoring one app must not erase the other app's recorded recovery versions.
    apps = dict(config["apps"])
    for name, old in (current.get("apps") or {}).items():
        if name in apps and not apps[name].get("installed") and not apps[name].get("version") and old.get("version"):
            apps[name] = old
    payload: dict[str, Any] = {
        **current,
        "schema_version": 1,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "storage": {
            "mount_point": config["storage"]["mount_point"],
            "expected_uuid": config["storage"]["expected_uuid"],
            "expected_label": config["storage"]["expected_label"],
            "expected_fstype": config["storage"]["expected_fstype"],
        },
        "apps": apps,
        "locations": config.get("locations", {}),
        "storage_mode": config["storage"].get("mode", "external"),
        "dashboard": config["dashboard"],
        "samba": config["samba"],
        "tailscale": config["tailscale"],
    }
    if extra:
        payload.update(extra)
    atomic_write_json(manifest_path, payload, mode=0o600)
    return manifest_path
