"""Non-destructive mounting, safe unmounting, and strictly-gated disk preparation."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
import tempfile
from typing import Any

from ..core.config import default_config, get_config_dir, get_backup_dir, load_config, save_config, sync_portable_manifest
from ..core.errors import ConflictError, SecurityError, ValidationError
from ..core.files import atomic_write_text, backup_file
from ..core.locations import default_locations
from ..core.locks import operation_lock
from ..core.runner import CommandRunner
from ..core.validation import validate_abs_path, validate_device_path, validate_label, validate_uuid
from .detector import INCOMPATIBLE_DB_FS, SPECIAL_FS_TYPES, detect_storage, parse_fstab
from .guard import SYSTEM_DATA, inspect_mountpoint, system_disk_info

ALLOWED_FORMAT_FS = {"ext4", "xfs", "btrfs"}


def _active_containers_using_path(runner: CommandRunner, mount_point: Path) -> list[str]:
    """Return running Docker containers that have bind mounts inside mount_point."""
    if not runner.which("docker"):
        return []
    ps = runner.run(["docker", "ps", "-q"], timeout=15, check=False)
    if ps.returncode:
        raise ConflictError("Nie można sprawdzić działania kontenerów. Sprawdź stan Dockera.")
    ids = ps.stdout.split()
    if not ids:
        return []
    insp = runner.run(["docker", "inspect", *ids], timeout=20, check=False)
    if insp.returncode != 0 or not insp.stdout.strip():
        raise ConflictError("Nie można sprawdzić użycia dysku przez kontenery.")
    mp_candidates = {str(mount_point).rstrip("/"), str(mount_point.resolve()).rstrip("/")}
    affected: list[str] = []
    for item in json.loads(insp.stdout):
        name = item.get("Name", "").lstrip("/")
        for mount in item.get("Mounts") or []:
            src = (mount.get("Source") or "").rstrip("/")
            if not src:
                continue
            src_candidates = {src, str(Path(src).resolve()).rstrip("/")}
            if any(sc == mp or sc.startswith(mp + "/") for sc in src_candidates for mp in mp_candidates):
                affected.append(name)
                break
    return sorted(set(affected))


def probe_device_readonly(
    runner: CommandRunner,
    device_path: str,
    *,
    fstype: str = "",
) -> dict[str, Any]:
    """
    Non-destructively inspect an unmounted (or mounted) partition for existing server data.
    Uses read-only mount with noload for journaled filesystems when temporarily mounting.
    """
    dev = validate_device_path(device_path)
    storage = detect_storage(runner, include_smart=False)
    part = next((p for p in storage["partitions"] if p["path"] == dev), None)
    if part is None:
        part = next((d for d in storage["disks"] if d["path"] == dev), None)
    if part is None:
        raise ValidationError(f"Nie znaleziono urządzenia {dev}.")

    detected_fs = (part.get("fstype") or "").strip()
    if fstype and detected_fs != fstype:
        raise ConflictError("Typ systemu plików zmienił się. Ponownie przeskanuj urządzenie.")
    if not detected_fs:
        return {
            "device": dev,
            "fstype": "",
            "inspected": False,
            "warning": "Nie rozpoznano systemu plików — NIE zakładaj, że dysk jest pusty. Może zawierać zaszyfrowane lub surowe dane.",
            "detected_apps": {},
        }
    if detected_fs in SPECIAL_FS_TYPES:
        return {
            "device": dev,
            "fstype": detected_fs,
            "inspected": False,
            "warning": f"Urządzenie używa warstwy {detected_fs} (LUKS/LVM/RAID). Odblokuj lub aktywuj wolumen przed montowaniem.",
            "detected_apps": {},
        }

    already_mounted = part.get("mountpoint")
    temp_dir: Path | None = None
    try:
        if already_mounted:
            root = Path(already_mounted)
        else:
            temp_dir = Path(tempfile.mkdtemp(prefix="sm-probe-"))
            opts = {"ext3": "ro,noload", "ext4": "ro,noload", "xfs": "ro,norecovery",
                    "btrfs": "ro,nologreplay"}.get(detected_fs, "ro")
            res = runner.run(["mount", "-o", opts, dev, str(temp_dir)], timeout=20, check=False)
            if res.returncode != 0:
                raise ConflictError("Nie można bezpiecznie odczytać dysku bez odtwarzania dziennika.")
            root = temp_dir
        summary = inspect_data_directory(root)
        return {
            "device": dev,
            "fstype": detected_fs,
            "uuid": part.get("uuid", ""),
            "label": part.get("label", ""),
            "already_mounted": bool(already_mounted),
            "inspected": True,
            "summary": summary,
        }
    finally:
        if temp_dir is not None:
            runner.run(["umount", str(temp_dir)], timeout=15, check=False)
            try:
                temp_dir.rmdir()
            except OSError:
                pass


def inspect_data_directory(root: Path) -> dict[str, Any]:
    """Scan a mounted data directory for Immich, Seafile, OnlyOffice, legacy layouts, and .server-manager."""
    top_entries = sorted(p.name for p in root.iterdir()) if root.is_dir() else []

    def _has_files(path: Path) -> bool:
        return path.is_dir() and any(path.iterdir())

    # Detect PostgreSQL major version from PG_VERSION
    def _pg_version(path: Path) -> str:
        # Immich PostgreSQL 19 uses a versioned cluster. Never read *.bak.
        candidates = [path / "PG_VERSION"]
        if path.name == "postgres" and path.parent.name == "immich":
            candidates.append(path / "19/PG_VERSION")
        versions = []
        for f in candidates:
            if f.is_symlink() or f.parent.is_symlink():
                return ""
            if f.is_file() and f.stat().st_size <= 16:
                value = f.read_text(encoding="utf-8", errors="replace").strip()
                if not value.isdigit() or (f.parent != path and value != "19"):
                    return ""
                versions.append(value)
        return versions[0] if len(versions) == 1 else ""

    # Detect MariaDB version hint
    def _mariadb_version(path: Path) -> str:
        for fname in ("mariadb_upgrade_info", "mysql_upgrade_info"):
            f = path / fname
            if f.is_file():
                return f.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0]
        return ""

    immich_lib = root / "immich" / "library"
    immich_pg = root / "immich" / "postgres"
    # Legacy/alternative layout detection
    immich_alt_lib = root / "immich" / "upload"
    seafile_data = root / "seafile" / "data"
    seafile_mysql = root / "seafile" / "mysql"
    seafile_oo = root / "seafile" / "onlyoffice"
    seafile_oo_pg = seafile_oo / "postgres"

    portable_manifest_path = root / ".server-manager" / "manifest.json"
    portable_manifest = None
    if portable_manifest_path.is_file():
        try:
            portable_manifest = json.loads(portable_manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            portable_manifest = {"corrupted": True}

    return {
        "root": str(root),
        "top_entries": top_entries[:50],
        "has_any_data": len([e for e in top_entries if e != "lost+found"]) > 0,
        "portable_config_found": portable_manifest is not None,
        "portable_manifest": portable_manifest,
        "immich": {
            "found": _has_files(immich_lib) or _has_files(immich_pg) or _has_files(immich_alt_lib),
            "library_present": _has_files(immich_lib) or _has_files(immich_alt_lib),
            "postgres_present": _has_files(immich_pg),
            "postgres_version": _pg_version(immich_pg),
            "legacy_upload_dir": _has_files(immich_alt_lib) and not _has_files(immich_lib),
        },
        "seafile": {
            "found": _has_files(seafile_data) or _has_files(seafile_mysql) or (
                seafile_oo.is_dir() and any(not item.is_dir() or item.is_symlink() or _has_files(item)
                                           for item in seafile_oo.iterdir())),
            "data_present": _has_files(seafile_data),
            "mysql_present": _has_files(seafile_mysql),
            "mariadb_version": _mariadb_version(seafile_mysql),
            "onlyoffice_present": _has_files(seafile_oo),
            "onlyoffice_postgres_version": _pg_version(seafile_oo_pg),
            "seahub_settings_present": (seafile_data / "seafile" / "conf" / "seahub_settings.py").is_file(),
        },
    }


def check_storage_switch(runner, cfg):
    """Prevent re-pointing systemd, Compose or stopped containers to another disk."""
    for name in ("immich","seafile"):
        stack = get_config_dir()/"stacks"/name
        if (cfg["apps"][name].get("installed") or (stack/".env").exists()
                or (stack/"compose.yaml").exists()
                or Path(f"/etc/systemd/system/server-manager-{name}.service").exists()):
            raise ConflictError("Przed zmianą dysku odinstaluj aplikacje z usunięciem lokalnej konfiguracji. Dane nie zostaną przeniesione.")
        if runner.which("docker"):
            result = runner.run(["docker","ps","-aq","--filter",f"label=com.docker.compose.project={name}"],
                                check=False, timeout=15)
            if result.returncode or result.stdout.strip():
                raise ConflictError("Sprawdź działanie Dockera i istniejące projekty Immich oraz Seafile przed zmianą dysku.")


def remember_previous_disk(cfg, uuid, path):
    storage = cfg["storage"]
    if (storage["expected_uuid"],storage["mount_point"]) == (uuid,str(path)):
        return
    if storage["expected_uuid"]:
        storage["previous"] = {"uuid":storage["expected_uuid"], "path":storage["mount_point"]}
    # Never associate the former disk's versions with an unrelated library.
    cfg["apps"] = default_config()["apps"]


def select_system_disk(runner, payload):
    if payload.get("confirmed") is not True:
        raise SecurityError("Potwierdź użycie dysku systemowego.")
    with operation_lock("storage"), operation_lock("docker"):
        cfg = load_config()
        storage = cfg["storage"]
        if (payload.get("previous_uuid") != storage["expected_uuid"]
                or payload.get("previous_path") != storage["mount_point"]):
            raise ConflictError("Wybór dysku zmienił się. Odśwież widok.")
        root = system_disk_info(runner)
        if validate_uuid(payload.get("uuid")) != root["uuid"]:
            raise ConflictError("Zmienił się UUID dysku systemowego. Odśwież widok.")
        check_storage_switch(runner, cfg)
        SYSTEM_DATA.mkdir(mode=0o755, exist_ok=True)
        if system_disk_info(runner)["uuid"] != root["uuid"]:
            raise ConflictError("Dysk zmienił się podczas operacji.")
        remember_previous_disk(cfg,root["uuid"],SYSTEM_DATA)
        storage.update(mode="system", configured=True, mount_point=str(SYSTEM_DATA),
                       expected_uuid=root["uuid"], expected_fstype=root["fstype"],
                       expected_label=root["label"], expected_partuuid=root["partuuid"],
                       require_uuid_match=True)
        save_config(cfg)
        return {"mode":"system", "mount_point":str(SYSTEM_DATA), "uuid":root["uuid"]}


def mount_existing_partition(
    runner: CommandRunner,
    *,
    device_path: str,
    mount_point: str = "/srv/archive",
    persist_fstab: bool = True,
    expected_uuid: str = "",
    set_as_data_disk: bool = True,
    fstab_path: Path = Path("/etc/fstab"),
) -> dict[str, Any]:
    """
    Non-destructively mount an existing partition by UUID.
    NEVER formats, NEVER alters partitions or labels, backs up /etc/fstab before editing.
    """
    dev = validate_device_path(device_path)
    mp = validate_abs_path(mount_point, "punkt montowania", forbid_server_manager_meta=True)

    if mp.resolve().is_relative_to(SYSTEM_DATA) or SYSTEM_DATA.is_relative_to(mp.resolve()):
        raise SecurityError("To miejsce jest zarezerwowane dla danych na dysku systemowym.")
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(mp)) or mp.is_symlink():
        raise ValidationError("Użyj zwykłej ścieżki bez spacji, znaków specjalnych i dowiązań.")
    with operation_lock("storage"):
        storage = detect_storage(runner, fstab_path=fstab_path, include_smart=False)
        target = next((p for p in storage["partitions"] if p["path"] == dev), None)
        if target is None:
            target = next((d for d in storage["disks"] if d["path"] == dev), None)
        if target is None:
            raise ValidationError(f"Nie znaleziono urządzenia {dev}.")
        if not storage["system_disks"]:
            raise SecurityError("Nie rozpoznano dysku systemowego. Nie zmieniono montowania.")
        if target["is_system_disk"]:
            raise SecurityError(f"Urządzenie {dev} należy do dysku systemowego i nie może zostać użyte jako dysk danych.")
        if not target["fstype"] or target["fstype"] in SPECIAL_FS_TYPES:
            raise ValidationError(
                f"Urządzenie {dev} nie posiada gotowego systemu plików (wykryto: {target['fstype'] or 'brak'})."
            )
        if target["duplicate_uuid"]:
            raise ConflictError(
                f"Wykryto zduplikowane UUID ({target['uuid']}). Rozwiąż konflikt przed trwałym montowaniem."
            )
        uuid_val = validate_uuid(target["uuid"])
        if expected_uuid and expected_uuid != uuid_val:
            raise ConflictError("Urządzenie zmieniło się od wyświetlenia listy dysków. Odśwież widok.")

        # Check if mount point is currently non-empty while unmounted (would hide files on OS disk)
        mp_state = inspect_mountpoint(runner, mp)
        if not mp_state["is_mounted"] and mp.is_dir():
            existing_items = [p.name for p in mp.iterdir()]
            if existing_items:
                raise ConflictError(
                    f"Katalog {mp} na dysku systemowym nie jest pusty ({', '.join(existing_items[:5])}). "
                    "Zamontowanie dysku ukryłoby te pliki. Przenieś lub sprawdź je przed montowaniem.",
                    details={"hidden_candidates": existing_items[:20]},
                )

        if mp_state["is_mounted"] and mp_state["uuid"] != uuid_val:
            raise ConflictError(f"W {mp} jest już zamontowany inny dysk. Nie zmieniono fstab.")
        if any(m != str(mp) for m in target["mountpoints"]):
            raise ConflictError("Wybrany dysk jest już zamontowany w innej lokalizacji.")
        previous = load_config()
        if set_as_data_disk and (previous["storage"]["expected_uuid"],previous["storage"]["mount_point"]) != (uuid_val,str(mp)):
            if previous["storage"]["expected_uuid"] or any(app.get("installed") for app in previous["apps"].values()):
                check_storage_switch(runner, previous)
            if not target["db_compatible_fs"] or target["ro"]:
                raise ConflictError("Wybierz zapisywalny system plików zgodny z bazami danych.")
        backup_path = None
        original = fstab_path.read_text(encoding="utf-8") if persist_fstab and fstab_path.exists() else ""
        existing = False
        for line in original.splitlines():
            cols = line.partition("#")[0].split()
            if len(cols) < 2:
                continue
            if cols[1] == str(mp) or cols[0] in (dev, f"UUID={uuid_val}"):
                if existing or cols[:2] != [f"UUID={uuid_val}", str(mp)]:
                    raise ConflictError("Konflikt z istniejącym wpisem fstab. Zachowano oryginalny plik.")
                existing = True
        mp.mkdir(parents=True, exist_ok=True)
        changed = False
        try:
            if persist_fstab and not existing:
                backup_path = backup_file(fstab_path, get_backup_dir() / "fstab", prefix="fstab-")
                line = f"UUID={uuid_val} {mp} {target['fstype']} defaults,noatime,nofail 0 2"
                atomic_write_text(fstab_path, original.rstrip("\n") + "\n" + line + "\n", mode=0o644)
                changed = True
                runner.run(["findmnt", "--verify", "--tab-file", str(fstab_path)], timeout=20)
                runner.run(["systemctl", "daemon-reload"], timeout=20)
            if not mp_state["is_mounted"]:
                args = ["mount", str(mp)] if existing else ["mount", f"UUID={uuid_val}", str(mp)]
                runner.run(args, timeout=30)
            verified = inspect_mountpoint(runner, mp)
            if not verified["is_mounted"] or verified["uuid"] != uuid_val:
                raise ConflictError(f"Nie potwierdzono montowania właściwego UUID w {mp}. Sprawdź stan dysku.")
        except Exception:
            if changed:
                if backup_path:
                    atomic_write_text(fstab_path, original, mode=0o644)
                else:
                    fstab_path.unlink(missing_ok=True)
                runner.run(["systemctl", "daemon-reload"], timeout=20, check=False)
            raise

        if set_as_data_disk:
            cfg = load_config()
            remember_previous_disk(cfg,uuid_val,mp)
            cfg["storage"].update(
                {
                    "mount_point": str(mp),
                    "expected_uuid": uuid_val,
                    "expected_partuuid": target.get("partuuid", ""),
                    "expected_fstype": target["fstype"],
                    "expected_label": target.get("label", ""),
                    "require_uuid_match": True,
                    "configured": True,
                    "mode": "external",
                }
            )
            save_config(cfg)

        discovered = inspect_data_directory(mp)
        return {
            "mounted": True,
            "device": dev,
            "mount_point": str(mp),
            "uuid": uuid_val,
            "label": target.get("label", ""),
            "fstype": target["fstype"],
            "fstab_backup": str(backup_path) if backup_path else None,
            "discovered": discovered,
            "db_compatible_fs": target["fstype"].lower() not in INCOMPATIBLE_DB_FS,
        }


def unmount_partition(
    runner: CommandRunner,
    *,
    mount_point: str = "/srv/archive",
    remove_from_fstab: bool = False,
    fstab_path: Path = Path("/etc/fstab"),
) -> dict[str, Any]:
    """Safely unmount a partition only if no Docker containers or active services hold it."""
    mp = validate_abs_path(mount_point, "punkt montowania")
    with operation_lock("storage"):
        active_containers = _active_containers_using_path(runner, mp)
        if active_containers:
            raise ConflictError(
                f"Nie można odmontować {mp}: używają go działające kontenery Docker ({', '.join(active_containers)}). "
                "Najpierw zatrzymaj aplikacje.",
                details={"containers": active_containers},
            )
        state = inspect_mountpoint(runner, mp)
        if not state["is_mounted"]:
            return {"unmounted": True, "already_unmounted": True, "mount_point": str(mp)}

        runner.run(["umount", str(mp)], timeout=30)

        backup_path: Path | None = None
        if remove_from_fstab and fstab_path.is_file():
            backup_path = backup_file(fstab_path, get_backup_dir() / "fstab", prefix="fstab-")
            lines = [
                line
                for line in fstab_path.read_text(encoding="utf-8").splitlines()
                if not (line.strip() and not line.strip().startswith("#") and len(line.split()) >= 2 and line.split()[1] == str(mp))
            ]
            atomic_write_text(fstab_path, "\n".join(lines) + "\n", mode=0o644)
            runner.run(["systemctl", "daemon-reload"], timeout=20, check=False)

        return {
            "unmounted": True,
            "mount_point": str(mp),
            "fstab_backup": str(backup_path) if backup_path else None,
        }


def prepare_new_disk(
    runner: CommandRunner,
    *,
    device_path: str,
    filesystem: str = "ext4",
    label: str = "archive",
    create_gpt_partition: bool = True,
    confirm_device: str = "",
    acknowledge_data_loss: bool = False,
) -> dict[str, Any]:
    """
    Explicit, multi-step confirmed destructive disk preparation mode.
    NEVER invoked during normal mounting or setup wizard auto-steps.
    """
    dev = validate_device_path(device_path)
    if filesystem not in ALLOWED_FORMAT_FS:
        raise ValidationError(f"Dozwolone systemy plików: {', '.join(sorted(ALLOWED_FORMAT_FS))}.")
    lbl = validate_label(label) if label else ""

    if not acknowledge_data_loss or confirm_device != dev:
        raise SecurityError(
            "Formatowanie wymaga jawnego potwierdzenia utraty danych oraz dokładnego powtórzenia ścieżki urządzenia.",
            remediation=f"Potwierdź dokładnie ścieżkę „{dev}” w trybie przygotowania dysku.",
        )

    with operation_lock("storage"):
        storage = detect_storage(runner, include_smart=False)
        all_devs = storage["disks"] + storage["partitions"]
        entry = next((d for d in all_devs if d["path"] == dev), None)
        if entry is None:
            raise ValidationError(f"Nie znaleziono urządzenia {dev}.")
        if not storage["system_disks"]:
            raise SecurityError("Nie zidentyfikowano dysku systemowego. Formatowanie jest zablokowane.")
        if entry["is_system_disk"]:
            raise SecurityError(
                f"KRYTYCZNA BLOKADA: Urządzenie {dev} należy do dysku systemowego. Formatowanie zablokowane!"
            )
        if entry["mountpoints"]:
            raise ConflictError(f"Urządzenie {dev} jest aktualnie zamontowane ({', '.join(entry['mountpoints'])}). Najpierw je odmontuj.")
        # Also block if any child partition on this disk is mounted
        mounted_children = [
            p["path"]
            for p in storage["partitions"]
            if p["disk_root"] == entry["disk_root"] and p["mountpoints"]
        ]
        if mounted_children:
            raise ConflictError(
                f"Dysk {dev} zawiera zamontowane partycje ({', '.join(mounted_children)}). Odmontuj je przed formatowaniem."
            )

        required = ["mkfs." + filesystem]
        if entry["type"] == "disk" and create_gpt_partition:
            required.extend(["parted", "partprobe", "udevadm"])
        missing = [tool for tool in required if not runner.which(tool)]
        if missing:
            raise ConflictError("Brak narzędzi do przygotowania dysku. Zainstaluj " + ", ".join(missing))
        target_part = dev
        if entry["type"] == "disk" and create_gpt_partition:
            runner.run(["parted", "-s", dev, "mklabel", "gpt"], timeout=30)
            runner.run(["parted", "-s", "-a", "optimal", dev, "mkpart", "primary", filesystem, "0%", "100%"], timeout=30)
            runner.run(["partprobe", dev], timeout=20)
            runner.run(["udevadm", "settle", "--timeout=10"], timeout=15)
            target_part = f"{dev}p1" if dev[-1].isdigit() else f"{dev}1"

        if filesystem == "ext4":
            args = ["mkfs.ext4", "-F"] + (["-L", lbl] if lbl else []) + [target_part]
        elif filesystem == "xfs":
            args = ["mkfs.xfs", "-f"] + (["-L", lbl] if lbl else []) + [target_part]
        else:
            args = ["mkfs.btrfs", "-f"] + (["-L", lbl] if lbl else []) + [target_part]
        runner.run(args, timeout=300)

        new_uuid = runner.run(["blkid", "-s", "UUID", "-o", "value", target_part], timeout=15).stdout.strip()
        return {
            "prepared": True,
            "device": dev,
            "partition": target_part,
            "filesystem": filesystem,
            "label": lbl,
            "uuid": new_uuid,
        }


def ensure_archive_directories(mount_point: str | Path = "/srv/archive", *, app: str | None = None) -> dict[str, str]:
    """Ensure target application data subdirectories exist on a verified mounted data disk."""
    mp = Path(mount_point)
    locations = default_locations(mp)
    subdirs = {
        "immich_cache": Path(locations["immich_cache"]),
        "immich_library": Path(locations["immich_library"]),
        "immich_postgres": Path(locations["immich_postgres"]),
        "seafile_data": Path(locations["seafile_data"]),
        "seafile_mysql": Path(locations["seafile_mysql"]),
        "seafile_onlyoffice": Path(locations["onlyoffice"]),
        "seafile_onlyoffice_postgres": mp / "seafile" / "onlyoffice" / "postgres",
        "seafile_onlyoffice_data": mp / "seafile" / "onlyoffice" / "data",
        "seafile_onlyoffice_logs": mp / "seafile" / "onlyoffice" / "logs",
        "seafile_onlyoffice_lib": mp / "seafile" / "onlyoffice" / "lib",
        "meta": Path(locations["meta"]),
    }
    if app:
        subdirs = {k:v for k,v in subdirs.items() if k.startswith(app + "_") or k == "meta"}
    for path in subdirs.values():
        if any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(mp)):
            raise SecurityError("Katalog danych nie może prowadzić przez dowiązanie symboliczne.")
    for key, path in subdirs.items():
        path.mkdir(parents=True, exist_ok=True)
        if key == "meta":
            os.chmod(path, 0o700)
    return {k: str(v) for k, v in subdirs.items()}
