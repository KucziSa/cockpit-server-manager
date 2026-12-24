"""System settings: boot mode (GUI/CLI), power button logind drop-in, metrics, and reboot/poweroff."""
from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import re
import shutil
from typing import Any

from ..core.errors import SecurityError, ValidationError
from ..core.files import atomic_write_text, ensure_dir
from ..core.locks import operation_lock
from ..core.runner import CommandRunner

POWER_DROPIN_PATH = Path("/etc/systemd/logind.conf.d/90-server-manager-power.conf")
ALLOWED_POWER_ACTIONS = ("poweroff", "suspend", "hibernate", "ignore")
DISPLAY_MANAGERS = ("gdm.service", "gdm3.service", "sddm.service", "lightdm.service", "lxdm.service", "display-manager.service")


def get_boot_mode(runner: CommandRunner) -> dict[str, Any]:
    """Read default boot target, current GUI state, and whether a desktop environment is installed."""
    default_res = runner.run(["systemctl", "get-default"], timeout=10, check=False)
    default_target = default_res.stdout.strip() or "unknown"

    dm_active = False
    dm_installed = False
    dm_unit = ""
    for dm in DISPLAY_MANAGERS:
        res = runner.run(["systemctl", "show", dm, "--property=LoadState,ActiveState"], timeout=10, check=False)
        props = dict(line.split("=", 1) for line in res.stdout.splitlines() if "=" in line)
        if props.get("LoadState") == "loaded":
            dm_installed = True
            dm_unit = dm
            if props.get("ActiveState") == "active":
                dm_active = True
                break

    return {
        "default_target": default_target,
        "default_gui": default_target == "graphical.target",
        "current_gui_active": dm_active,
        "gui_installed": dm_installed,
        "display_manager": dm_unit,
    }


def set_boot_mode(
    runner: CommandRunner,
    *,
    mode: str,
    scope: str = "default",
) -> dict[str, Any]:
    """
    Configure GUI vs text boot mode without touching Cockpit, Docker, Samba, or Tailscale.
    - scope='default': permanent `systemctl set-default graphical.target|multi-user.target`
    - scope='once': start or stop display manager for the current session only.
    """
    if mode not in ("graphical", "multi-user"):
        raise ValidationError("Tryb musi być 'graphical' albo 'multi-user'.")
    if scope not in ("default", "once"):
        raise ValidationError("Zakres musi być 'default' albo 'once'.")

    target = "graphical.target" if mode == "graphical" else "multi-user.target"
    with operation_lock("system"):
        info = get_boot_mode(runner)
        if mode == "graphical" and not info["gui_installed"]:
            raise ValidationError(
                "Na serwerze nie wykryto zainstalowanego środowiska graficznego (display-manager). "
                "Zainstaluj środowisko graficzne przed włączeniem trybu GUI."
            )
        if scope == "default":
            runner.run(["systemctl", "set-default", target], timeout=20)
        else:
            dm = info["display_manager"] or "display-manager.service"
            runner.run(["systemctl", "start" if mode == "graphical" else "stop", dm], timeout=30)
    return get_boot_mode(runner)


def get_power_button_config(
    runner: CommandRunner,
    *,
    dropin_path: Path = POWER_DROPIN_PATH,
) -> dict[str, Any]:
    """Read HandlePowerKey from our logind drop-in and detect active desktop inhibitors."""
    action = "default"
    if dropin_path.is_file():
        m = re.search(r"^\s*HandlePowerKey\s*=\s*(\S+)", dropin_path.read_text(encoding="utf-8", errors="replace"), re.M)
        if m:
            action = m.group(1).strip()

    hibernate_available = False
    power_state = Path("/sys/power/state")
    if power_state.is_file():
        hibernate_available = "disk" in power_state.read_text(encoding="utf-8", errors="replace").split()

    # Check if a GUI session holds a handle-power-key inhibitor
    inhibitors: list[str] = []
    inh = runner.run(["systemd-inhibit", "--list", "--no-legend"], timeout=10, check=False)
    if inh.returncode == 0:
        for line in inh.stdout.splitlines():
            if "handle-power-key" in line:
                inhibitors.append(line.strip())

    return {
        "action": action,
        "recommended": "poweroff",
        "dropin_path": str(dropin_path),
        "hibernate_available": hibernate_available,
        "gui_inhibitors": inhibitors,
        "has_gui_conflict": len(inhibitors) > 0,
    }


def set_power_button_config(
    runner: CommandRunner,
    action: str,
    *,
    dropin_path: Path = POWER_DROPIN_PATH,
) -> dict[str, Any]:
    """Write dedicated /etc/systemd/logind.conf.d/ drop-in (never overwrites /etc/systemd/logind.conf)."""
    if action not in ALLOWED_POWER_ACTIONS:
        raise ValidationError(f"Dozwolone akcje przycisku zasilania: {', '.join(ALLOWED_POWER_ACTIONS)}.")
    with operation_lock("system"):
        ensure_dir(dropin_path.parent, mode=0o755)
        content = (
            "# Managed by server-manager (Procesy)\n"
            "[Login]\n"
            f"HandlePowerKey={action}\n"
            "HandlePowerKeyLongPress=poweroff\n"
        )
        atomic_write_text(dropin_path, content, mode=0o644)
        # Reload logind safely without terminating active sessions
        runner.run(["systemctl", "kill", "-s", "HUP", "systemd-logind.service"], timeout=15, check=False)
    return get_power_button_config(runner, dropin_path=dropin_path)


def _read_temperatures(runner: CommandRunner) -> list[dict[str, Any]]:
    temps: list[dict[str, Any]] = []
    thermal_root = Path("/sys/class/thermal")
    if thermal_root.is_dir():
        for zone in sorted(thermal_root.glob("thermal_zone*")):
            tfile = zone / "temp"
            type_file = zone / "type"
            if tfile.is_file():
                try:
                    raw_val = int(tfile.read_text(encoding="utf-8").strip())
                    label = type_file.read_text(encoding="utf-8").strip() if type_file.is_file() else zone.name
                    temps.append({"sensor": label, "temp_c": round(raw_val / 1000.0, 1)})
                except (ValueError, OSError):
                    pass
    return temps


def _read_os_info() -> dict[str, str]:
    info: dict[str, str] = {"pretty_name": platform.platform(), "id": "", "version_id": "", "codename": ""}
    os_release = Path("/etc/os-release")
    if os_release.is_file():
        for line in os_release.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                v = v.strip().strip('"')
                if k == "PRETTY_NAME":
                    info["pretty_name"] = v
                elif k == "ID":
                    info["id"] = v
                elif k == "VERSION_ID":
                    info["version_id"] = v
                elif k == "VERSION_CODENAME":
                    info["codename"] = v
    return info


def get_system_overview(runner: CommandRunner) -> dict[str, Any]:
    """Gather host info, uptime, CPU, RAM, disks, network addresses, temperatures, boot & power settings."""
    hostname = runner.run(["hostname"], timeout=5, check=False).stdout.strip() or platform.node()
    load1, load5, load15 = os.getloadavg() if hasattr(os, "getloadavg") else (0.0, 0.0, 0.0)
    cpu_count = os.cpu_count() or 1

    # Uptime
    uptime_seconds = 0
    uptime_file = Path("/proc/uptime")
    if uptime_file.is_file():
        try:
            uptime_seconds = int(float(uptime_file.read_text(encoding="utf-8").split()[0]))
        except (ValueError, OSError):
            pass

    # Memory
    mem_total = 0
    mem_avail = 0
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        for line in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("MemTotal:"):
                mem_total = int(line.split()[1]) * 1024
            elif line.startswith("MemAvailable:"):
                mem_avail = int(line.split()[1]) * 1024

    # Root & data disk usage
    root_usage = shutil.disk_usage("/")

    # Network addresses
    ips: list[dict[str, str]] = []
    ip_res = runner.run(["ip", "-j", "addr"], timeout=10, check=False)
    if ip_res.returncode == 0 and ip_res.stdout.strip():
        try:
            for iface in json.loads(ip_res.stdout):
                ifname = iface.get("ifname", "")
                if ifname == "lo":
                    continue
                for addr in iface.get("addr_info") or []:
                    if addr.get("family") in ("inet", "inet6") and addr.get("scope") == "global":
                        ips.append({"iface": ifname, "family": addr["family"], "address": addr.get("local", "")})
        except json.JSONDecodeError:
            pass

    return {
        "hostname": hostname,
        "os": _read_os_info(),
        "kernel": platform.release(),
        "arch": platform.machine(),
        "uptime_seconds": uptime_seconds,
        "cpu": {
            "cores": cpu_count,
            "load_1m": round(load1, 2),
            "load_5m": round(load5, 2),
            "load_15m": round(load15, 2),
            "load_percent": min(100, round((load1 / cpu_count) * 100)),
        },
        "memory": {
            "total_bytes": mem_total,
            "available_bytes": mem_avail,
            "used_bytes": max(0, mem_total - mem_avail),
            "used_percent": round(((mem_total - mem_avail) / mem_total) * 100, 1) if mem_total else 0.0,
        },
        "root_disk": {
            "total_bytes": root_usage.total,
            "used_bytes": root_usage.used,
            "free_bytes": root_usage.free,
            "used_percent": round((root_usage.used / root_usage.total) * 100, 1) if root_usage.total else 0.0,
        },
        "temperatures": _read_temperatures(runner),
        "network": ips,
        "boot_mode": get_boot_mode(runner),
        "power_button": get_power_button_config(runner),
    }


def system_power_action(runner: CommandRunner, action: str, *, confirmed: bool = False) -> dict[str, Any]:
    """Reboot or power off the server only with explicit confirmation."""
    if action not in ("reboot", "poweroff"):
        raise ValidationError("Dozwolone akcje: reboot lub poweroff.")
    if not confirmed:
        raise SecurityError(f"Akcja systemowa „{action}” wymaga jawnego potwierdzenia.")
    # Schedule 2 seconds in the future so JSON response returns cleanly to Cockpit UI
    flag = "-r" if action == "reboot" else "-P"
    runner.run(["shutdown", flag, "+0", f"Zainicjowano przez panel Procesy ({action})"], timeout=15)
    return {"scheduled": True, "action": action}
