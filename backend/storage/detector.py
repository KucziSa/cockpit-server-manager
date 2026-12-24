"""Non-destructive disk, partition, fstab, SMART, LUKS/LVM/RAID, and conflict detection."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..core.runner import CommandRunner

SYSTEM_MOUNTS = {"/", "/boot", "/boot/efi", "/var", "/usr", "/etc"}
INCOMPATIBLE_DB_FS = {"vfat", "fat32", "msdos", "exfat", "ntfs", "ntfs3", "fuseblk"}
SPECIAL_FS_TYPES = {"crypto_LUKS", "LVM2_member", "linux_raid_member", "swap"}


def parse_fstab(fstab_path: Path = Path("/etc/fstab")) -> list[dict[str, Any]]:
    """Parse /etc/fstab entries without modifying the file."""
    if not fstab_path.is_file():
        return []
    entries: list[dict[str, Any]] = []
    for lineno, raw in enumerate(fstab_path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 4:
            continue
        spec, target, fstype, options = parts[:4]
        dump = parts[4] if len(parts) > 4 else "0"
        passno = parts[5] if len(parts) > 5 else "0"
        uuid_val = spec.split("=", 1)[1].strip("\"'") if spec.startswith("UUID=") else ""
        partuuid_val = spec.split("=", 1)[1].strip("\"'") if spec.startswith("PARTUUID=") else ""
        entries.append(
            {
                "line": lineno,
                "spec": spec,
                "uuid": uuid_val,
                "partuuid": partuuid_val,
                "target": target,
                "fstype": fstype,
                "options": options,
                "dump": dump,
                "passno": passno,
                "uses_unstable_dev": spec.startswith("/dev/sd") or spec.startswith("/dev/nvme"),
            }
        )
    return entries


def _flatten_devices(nodes: list[dict[str, Any]], parent_disk: str | None = None) -> list[dict[str, Any]]:
    flat: list[dict[str, Any]] = []
    for node in nodes:
        dev_type = node.get("type", "")
        path = node.get("path") or (f"/dev/{node['name']}" if node.get("name") else "")
        disk_root = path if dev_type == "disk" else parent_disk
        mounts = [m for m in (node.get("mountpoints") or []) if m]
        if node.get("mountpoint") and node["mountpoint"] not in mounts:
            mounts.append(node["mountpoint"])
        entry = {
            "name": node.get("name", ""),
            "path": path,
            "pkname": node.get("pkname") or "",
            "disk_root": disk_root or path,
            "type": dev_type,
            "size": int(node.get("size") or 0),
            "model": (node.get("model") or "").strip(),
            "serial": (node.get("serial") or "").strip(),
            "tran": (node.get("tran") or "").strip(),
            "fstype": (node.get("fstype") or "").strip(),
            "uuid": (node.get("uuid") or "").strip(),
            "partuuid": (node.get("partuuid") or "").strip(),
            "label": (node.get("label") or "").strip(),
            "mountpoints": mounts,
            "mountpoint": mounts[0] if mounts else "",
            "ro": bool(node.get("ro")),
            "rm": bool(node.get("rm")),
            "fssize": int(node.get("fssize") or 0) if node.get("fssize") else 0,
            "fsavail": int(node.get("fsavail") or 0) if node.get("fsavail") else 0,
            "fsused": int(node.get("fsused") or 0) if node.get("fsused") else 0,
            "fsuse_pct": (node.get("fsuse%") or "").strip(),
            "children_count": len(node.get("children") or []),
            "is_encrypted": (node.get("fstype") or "") == "crypto_LUKS" or dev_type == "crypt",
            "is_lvm": (node.get("fstype") or "") == "LVM2_member" or dev_type == "lvm",
            "is_raid": (node.get("fstype") or "") == "linux_raid_member" or dev_type.startswith("raid"),
        }
        flat.append(entry)
        if node.get("children"):
            flat.extend(_flatten_devices(node["children"], parent_disk=disk_root))
    return flat


def read_smart_health(runner: CommandRunner, device_path: str) -> dict[str, Any]:
    """Read non-destructive SMART health info if smartctl is available."""
    if not runner.which("smartctl"):
        return {"available": False, "status": "smartctl niedostępny"}
    res = runner.run(["smartctl", "-H", "-A", "-j", device_path], timeout=15, check=False)
    if not res.stdout.strip():
        return {"available": False, "status": "brak danych SMART"}
    try:
        payload = json.loads(res.stdout)
    except json.JSONDecodeError:
        return {"available": False, "status": "nieczytelna odpowiedź SMART"}
    passed = payload.get("smart_status", {}).get("passed")
    temp = payload.get("temperature", {}).get("current")
    power_hours = payload.get("power_on_time", {}).get("hours")
    return {
        "available": True,
        "passed": passed,
        "status": "OK" if passed is True else ("OSTRZEŻENIE" if passed is False else "Nieznany"),
        "temperature_c": temp,
        "power_on_hours": power_hours,
    }


def detect_storage(
    runner: CommandRunner,
    *,
    fstab_path: Path = Path("/etc/fstab"),
    include_smart: bool = True,
) -> dict[str, Any]:
    """Perform a complete, non-destructive storage audit of the host."""
    res = runner.run(
        [
            "lsblk",
            "-J",
            "-b",
            "-o",
            "NAME,KNAME,PATH,PKNAME,TYPE,SIZE,MODEL,SERIAL,TRAN,FSTYPE,UUID,PARTUUID,LABEL,MOUNTPOINT,MOUNTPOINTS,RO,RM,FSSIZE,FSAVAIL,FSUSED,FSUSE%",
        ],
        timeout=20,
    )
    raw = json.loads(res.stdout or "{}")
    devices = _flatten_devices(raw.get("blockdevices") or [])

    # Determine which physical disks host system mounts (/, /boot, /boot/efi, swap)
    system_disks: set[str] = set()
    for dev in devices:
        if any(m in SYSTEM_MOUNTS or m == "[SWAP]" for m in dev["mountpoints"]):
            system_disks.add(dev["disk_root"])
        if dev["fstype"] == "swap" and dev["mountpoints"]:
            system_disks.add(dev["disk_root"])

    # Detect duplicate UUIDs across devices
    uuid_owners: dict[str, list[str]] = {}
    for dev in devices:
        if dev["uuid"]:
            uuid_owners.setdefault(dev["uuid"], []).append(dev["path"])
    duplicate_uuids = {u: paths for u, paths in uuid_owners.items() if len(paths) > 1}

    # Parse /etc/fstab and map entries
    fstab_entries = parse_fstab(fstab_path)
    fstab_by_uuid = {e["uuid"]: e for e in fstab_entries if e["uuid"]}
    fstab_by_target: dict[str, list[dict[str, Any]]] = {}
    for entry in fstab_entries:
        fstab_by_target.setdefault(entry["target"], []).append(entry)
    mountpoint_conflicts = {t: es for t, es in fstab_by_target.items() if len(es) > 1}

    disks: list[dict[str, Any]] = []
    partitions: list[dict[str, Any]] = []
    warnings: list[str] = []

    if duplicate_uuids:
        warnings.append(
            "Wykryto zduplikowane UUID na różnych urządzeniach: "
            + ", ".join(f"{u} ({', '.join(ps)})" for u, ps in duplicate_uuids.items())
        )
    if mountpoint_conflicts:
        warnings.append("Wykryto zduplikowane punkty montowania w /etc/fstab: " + ", ".join(mountpoint_conflicts))

    for dev in devices:
        if dev["type"] == "loop":
            continue
        is_system = dev["disk_root"] in system_disks
        dev["is_system_disk"] = is_system
        dev["duplicate_uuid"] = dev["uuid"] in duplicate_uuids if dev["uuid"] else False
        dev["fstab"] = fstab_by_uuid.get(dev["uuid"]) if dev["uuid"] else None
        dev["db_compatible_fs"] = (
            bool(dev["fstype"]) and dev["fstype"].lower() not in INCOMPATIBLE_DB_FS and dev["fstype"] not in SPECIAL_FS_TYPES
        )
        # Never assume a device with unknown fstype is empty!
        dev["unknown_fs_warning"] = (
            dev["type"] in ("part", "lvm", "crypt", "raid1", "raid5", "raid10")
            and not dev["fstype"]
            and not dev["children_count"]
        )
        if dev["type"] == "disk":
            if include_smart:
                dev["smart"] = read_smart_health(runner, dev["path"])
            else:
                dev["smart"] = {"available": False, "status": "pominięto"}
            disks.append(dev)
        else:
            partitions.append(dev)

    return {
        "disks": disks,
        "partitions": partitions,
        "fstab": fstab_entries,
        "system_disks": sorted(system_disks),
        "duplicate_uuids": duplicate_uuids,
        "mountpoint_conflicts": list(mountpoint_conflicts.keys()),
        "warnings": warnings,
    }
