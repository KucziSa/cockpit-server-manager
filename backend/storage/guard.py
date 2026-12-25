"""Mount Guard: strictly blocks apps from writing to unmounted /srv/archive on the OS disk."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
from typing import Any

from ..core.config import load_config, save_config
from ..core.errors import MountGuardError, SecurityError, ValidationError
from ..core.locks import operation_lock
from ..core.runner import CommandRunner
from .detector import INCOMPATIBLE_DB_FS

SYSTEM_DATA = Path("/srv/server-manager-data")
MIN_FREE_BYTES_DEFAULT = 1 * 1024 * 1024 * 1024  # 1 GiB minimum free space safety floor


def save_space_limits(data):
    keys = ("warn", "critical", "block")
    if any(type(data.get(k)) is not int for k in keys) or not 1 <= data["warn"] < data["critical"] < data["block"] <= 100:
        raise ValidationError("Podaj trzy rosnące progi od 1 do 100 procent.")
    with operation_lock("storage"):
        config = load_config()
        config["space"] = {k: data[k] for k in keys}
        save_config(config)
        return config["space"]


def inspect_mountpoint(runner: CommandRunner, mount_point: str | Path) -> dict[str, Any]:
    """Query findmnt to determine whether mount_point is a real, active mountpoint."""
    mp = str(Path(mount_point))
    res = runner.run(
        ["findmnt", "-J", "-o", "TARGET,SOURCE,FSTYPE,UUID,PARTUUID,LABEL,OPTIONS", "--target", mp],
        timeout=15,
        check=False,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return {"is_mounted": False, "target": "", "source": "", "fstype": "", "uuid": "", "label": ""}
    try:
        payload = json.loads(res.stdout)
    except json.JSONDecodeError:
        return {"is_mounted": False, "target": "", "source": "", "fstype": "", "uuid": "", "label": ""}
    filesystems = payload.get("filesystems") or []
    if not filesystems:
        return {"is_mounted": False, "target": "", "source": "", "fstype": "", "uuid": "", "label": ""}
    fs = filesystems[0]
    actual_target = fs.get("target", "")
    # CRITICAL: findmnt --target returns '/' if /srv/archive is just a plain directory on the root disk!
    is_exact_mount = actual_target.rstrip("/") == mp.rstrip("/")
    return {
        "is_mounted": is_exact_mount,
        "actual_target": actual_target,
        "source": fs.get("source", ""),
        "fstype": fs.get("fstype", ""),
        "uuid": fs.get("uuid", "") or "",
        "partuuid": fs.get("partuuid", "") or "",
        "label": fs.get("label", "") or "",
        "options": fs.get("options", "") or "",
    }


def system_disk_info(runner):
    """Only allow the dedicated directory on the actual root filesystem."""
    path = SYSTEM_DATA
    parent = path.parent
    if not parent.is_dir() or path.resolve() != path or path.is_symlink():
        raise SecurityError("Katalog systemowy lub jego rodzic jest dowiązaniem albo jest niedostępny.")
    if path.exists() and not path.is_dir():
        raise SecurityError("Ścieżka danych systemowych nie jest katalogiem.")
    probe = path if path.exists() else parent
    root = inspect_mountpoint(runner, "/")
    location = inspect_mountpoint(runner, probe)
    if (not root["is_mounted"] or not root["source"] or not root["uuid"]
            or root["fstype"] not in ("ext4","btrfs","xfs")
            or "ro" in root["options"].split(",")
            or location.get("actual_target") != "/"
            or location["source"] != root["source"] or location["uuid"] != root["uuid"]
            or "ro" in location["options"].split(",")
            or probe.stat().st_dev != Path("/").stat().st_dev):
        raise MountGuardError("Wymagany jest zapisywalny system plików / z UUID (ext4, Btrfs lub XFS) bez dodatkowego montowania w katalogu danych.")
    return root


def system_option(runner):
    cfg = load_config()["storage"]
    result = dict(path=str(SYSTEM_DATA), selected=cfg.get("mode")=="system",
                  previous_uuid=cfg["expected_uuid"], previous_path=cfg["mount_point"],
                  last_location=cfg.get("previous"))
    try:
        info = system_disk_info(runner)
        return dict(result, uuid=info["uuid"], source=info["source"], free=shutil.disk_usage("/").free)
    except (SecurityError, MountGuardError, OSError, RuntimeError) as exc:
        return dict(result, error=str(exc))


def verify_mount_guard(
    runner: CommandRunner,
    *,
    app: str | None = None,
    mount_point: str | Path | None = None,
    expected_uuid: str | None = None,
    min_free_bytes: int = MIN_FREE_BYTES_DEFAULT,
    check_writable: bool = True,
    raise_on_error: bool = True,
) -> dict[str, Any]:
    """
    Verify all safety invariants before starting, installing, updating, or recovering an app:
    1. External mode requires a distinct mount and never falls back to root.
    2. System mode requires a fixed directory on the confirmed root filesystem.
    3. Mounted UUID matches configured expected_uuid (when configured).
    4. Filesystem is compatible with PostgreSQL/MariaDB (rejects FAT/exFAT/NTFS).
    5. Mount is not read-only and has enough free space.
    """
    settings = load_config()
    cfg = settings["storage"]
    limits = settings["space"]
    mp = Path(mount_point or cfg["mount_point"])
    exp_uuid = expected_uuid if expected_uuid is not None else cfg.get("expected_uuid", "")


    checks: list[dict[str, Any]] = []
    errors: list[str] = []

    mode = cfg.get("mode","external")
    if mode == "system":
        try:
            if (mp != SYSTEM_DATA or cfg["mount_point"] != str(SYSTEM_DATA)
                    or not cfg.get("configured") or cfg["expected_uuid"] != exp_uuid
                    or not SYSTEM_DATA.is_dir()):
                raise MountGuardError("Sprawdź zatwierdzony katalog na dysku systemowym.")
            mp_info = system_disk_info(runner)
            checks.append({"name":"system_directory","ok":True})
        except (SecurityError, MountGuardError, OSError, RuntimeError) as exc:
            errors.append(str(exc))
            checks.append({"name":"system_directory","ok":False})
            mp_info = dict(is_mounted=False,source="",uuid="",fstype="",options="")
    else:
        if mode != "external" or mp == SYSTEM_DATA:
            errors.append("Nieprawidłowy tryb dysku danych.")
        mp_info = inspect_mountpoint(runner, mp)
        root_info = inspect_mountpoint(runner, "/")

        # 1. Exact mountpoint check
        if not mp_info["is_mounted"]:
            errors.append(
                f"Katalog {mp} NIE jest rzeczywistym punktem montowania (należy do {mp_info.get('actual_target') or '/'}). "
                "Zablokowano operację, aby uniknąć zapisu danych na dysku systemowym."
            )
            checks.append({"name": "mountpoint", "ok": False, "detail": mp_info})
        else:
            checks.append({"name": "mountpoint", "ok": True, "detail": mp_info})

        # 2. Must not be the same source/UUID as root filesystem
        if not root_info["is_mounted"] or not root_info["source"] or not mp_info["source"]:
            errors.append("Nie można ustalić urządzenia systemowego lub urządzenia danych.")
            checks.append({"name": "separate_from_root", "ok": False})
        elif mp_info["is_mounted"] and (mp_info["source"] == root_info["source"]
                                        or (root_info["uuid"] and root_info["uuid"] == mp_info["uuid"])):

            errors.append(f"Punkt montowania {mp} wskazuje na to samo urządzenie co systemowy '/' ({mp_info['source']}).")
            checks.append({"name": "separate_from_root", "ok": False})
        else:
            checks.append({"name": "separate_from_root", "ok": mp_info["is_mounted"]})

    # 3. Expected UUID match
    actual_uuid = mp_info.get("uuid", "")
    if mp_info["is_mounted"] and not actual_uuid and mp_info.get("source"):
        blkid = runner.run(["blkid", "-s", "UUID", "-o", "value", mp_info["source"]], timeout=10, check=False)
        if blkid.returncode == 0:
            actual_uuid = blkid.stdout.strip()
            mp_info["uuid"] = actual_uuid

    if not exp_uuid:
        errors.append("Najpierw wybierz i zatwierdź dysk danych w zakładce Dyski. Brak zapisanego UUID.")
        checks.append({"name": "uuid_match", "ok": False})
    elif exp_uuid:
        if actual_uuid != exp_uuid:
            errors.append(
                f"Niezgodny UUID dysku danych w {mp}: oczekiwano {exp_uuid}, zamontowano {actual_uuid or 'brak'}."
            )
            checks.append({"name": "uuid_match", "ok": False, "expected": exp_uuid, "actual": actual_uuid})
        else:
            checks.append({"name": "uuid_match", "ok": True, "expected": exp_uuid, "actual": actual_uuid})


    # 4. Filesystem compatibility
    fstype = (mp_info.get("fstype") or "").lower()
    if mp_info["is_mounted"] and (not fstype or fstype in INCOMPATIBLE_DB_FS):
        errors.append(
            f"System plików „{fstype}” w {mp} nie obsługuje uprawnień POSIX ani baz danych PostgreSQL/MariaDB."
        )
        checks.append({"name": "fs_compatible", "ok": False, "fstype": fstype})
    else:
        checks.append({"name": "fs_compatible", "ok": mp_info["is_mounted"], "fstype": fstype})

    # 5. Read-only / writable & free space
    opts = set((mp_info.get("options") or "").split(","))
    if mp_info["is_mounted"] and "ro" in opts:
        errors.append(f"Dysk danych {mp} jest zamontowany wyłącznie do odczytu (ro).")
        checks.append({"name": "writable", "ok": False})
    elif mp_info["is_mounted"] and check_writable and mp.is_dir():
        writable = os.access(mp, os.W_OK)
        if not writable:
            errors.append(f"Brak uprawnień zapisu do punktu montowania {mp}.")
        checks.append({"name": "writable", "ok": writable})
    else:
        checks.append({"name": "writable", "ok": mp_info["is_mounted"]})

    free_bytes = 0
    total_bytes = 0
    if mp_info["is_mounted"] and mp.is_dir():
        usage = shutil.disk_usage(mp)
        free_bytes = usage.free
        total_bytes = usage.total
        if free_bytes < min_free_bytes:
            errors.append(
                f"Za mało wolnego miejsca na {mp}: {free_bytes // (1024**2)} MiB (wymagane co najmniej {min_free_bytes // (1024**2)} MiB)."
            )
            checks.append({"name": "free_space", "ok": False, "free_bytes": free_bytes, "total_bytes": total_bytes})
        else:
            checks.append({"name": "free_space", "ok": True, "free_bytes": free_bytes, "total_bytes": total_bytes})

    if mp_info["is_mounted"]:
        if not mp.is_dir() or mp.is_symlink():
            errors.append("Katalog montowania nie istnieje lub jest dowiązaniem.")
        else:
            for relative in (".server-manager", ".server-manager/secrets", ".server-manager/stacks",
                             ".server-manager/manifest.json", ".server-manager/secrets/immich.env",
                             ".server-manager/secrets/seafile.env", "immich", "seafile",
                             "immich/cache", "immich/library", "immich/postgres", "seafile/data", "seafile/mysql",
                             "seafile/onlyoffice", "seafile/onlyoffice/postgres", "seafile/onlyoffice/lib",
                             "seafile/onlyoffice/data", "seafile/onlyoffice/logs", "seafile/data/seafile",
                             "seafile/data/seafile/conf"):
                if app in ("immich","seafile") and not relative.startswith(".server-manager") and relative.split("/")[0] != app:
                    continue
                path = mp / relative
                if path.is_symlink() or (path.exists() and (path.stat().st_dev != mp.stat().st_dev or path.is_mount())):
                    errors.append(f"Ścieżka {path} wychodzi poza zatwierdzony dysk lub jest dowiązaniem.")
    percent = round(100 * (total_bytes-free_bytes) / total_bytes, 1) if total_bytes else 0
    level = next((key for key in ("block", "critical", "warn") if percent >= limits[key]), "ok")
    if level == "block" and app in ("immich","seafile") and min_free_bytes > MIN_FREE_BYTES_DEFAULT:
        errors.append(f"Dysk zajęty w {percent}%. Przekroczono próg instalacji i aktualizacji.")
    result = {
        "mode": mode,
        "space": {"limits": limits, "percent": percent, "level": level},
        "ok": len(errors) == 0,
        "app": app,
        "mount_point": str(mp),
        "mount": mp_info,
        "free_bytes": free_bytes,
        "total_bytes": total_bytes,
        "checks": checks,
        "errors": errors,
    }
    if errors and raise_on_error:
        raise MountGuardError(
            " ".join(errors),
            details=result,
            remediation="Sprawdź wybraną lokalizację, UUID i wolne miejsce w zakładce Dyski i pamięć masowa.",
        )
    return result
