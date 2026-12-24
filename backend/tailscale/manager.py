"""Tailscale daemon, authentication, MagicDNS, peers, and Tailscale Serve management."""
from __future__ import annotations

import ipaddress
import json
from pathlib import Path
import re
from typing import Any, Callable

from ..core.config import load_config, save_config
from ..core.errors import AppError, ConflictError, SecurityError, ValidationError
from ..core.locks import operation_lock
from ..core.runner import CommandRunner
from ..core.validation import (
    require_non_control_str,
    validate_ip_or_host,
    validate_port,
    validate_url_path,
)


def _detect_debian_codename() -> str:
    os_release = Path("/etc/os-release")
    if os_release.is_file():
        for line in os_release.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("VERSION_CODENAME="):
                return line.split("=", 1)[1].strip().strip('"')
    return "trixie"


def get_tailscale_status(runner: CommandRunner) -> dict[str, Any]:
    """Distinguish tailscaled daemon state from login/tailnet connection state."""
    installed = bool(runner.which("tailscale"))
    unit_res = runner.run(
        ["systemctl", "show", "tailscaled.service", "--property=LoadState,ActiveState,SubState,UnitFileState"],
        timeout=15,
        check=False,
    )
    props = dict(line.split("=", 1) for line in unit_res.stdout.splitlines() if "=" in line)
    daemon_running = props.get("ActiveState") == "active"
    autostart = props.get("UnitFileState") == "enabled"

    result: dict[str, Any] = {
        "installed": installed,
        "daemon": {
            "loaded": props.get("LoadState") == "loaded",
            "running": daemon_running,
            "active_state": props.get("ActiveState", "inactive"),
            "autostart": autostart,
        },
        "version": "",
        "backend_state": "Stopped" if not daemon_running else "Unknown",
        "connected": False,
        "logged_in": False,
        "auth_url": "",
        "ipv4": "",
        "ipv6": "",
        "hostname": "",
        "magic_dns": "",
        "peers": [],
        "serve_live": {},
        "managed_services": load_config()["tailscale"].get("managed_serve", []),
        "external_serve_ports": [],
    }

    if not installed:
        return result

    ver = runner.run(["tailscale", "version"], timeout=10, check=False)
    if ver.returncode == 0 and ver.stdout.strip():
        result["version"] = ver.stdout.splitlines()[0].strip()

    if daemon_running:
        st = runner.run(["tailscale", "status", "--json"], timeout=15, check=False)
        if st.returncode == 0 and st.stdout.strip():
            try:
                data = json.loads(st.stdout)
                backend_state = data.get("BackendState", "Unknown")
                self_node = data.get("Self") or {}
                ips = self_node.get("TailscaleIPs") or data.get("TailscaleIPs") or []
                ipv4 = next((x for x in ips if ipaddress.ip_address(x).version == 4), "")
                ipv6 = next((x for x in ips if ipaddress.ip_address(x).version == 6), "")
                peers = [
                    {
                        "hostname": p.get("HostName", ""),
                        "dns_name": (p.get("DNSName") or "").rstrip("."),
                        "ips": p.get("TailscaleIPs") or [],
                        "online": bool(p.get("Online", False)),
                        "os": p.get("OS", ""),
                    }
                    for p in (data.get("Peer") or {}).values()
                ]
                result.update(
                    {
                        "backend_state": backend_state,
                        "connected": backend_state == "Running",
                        "logged_in": backend_state not in ("NeedsLogin", "NoState"),
                        "auth_url": data.get("AuthURL", ""),
                        "ipv4": ipv4,
                        "ipv6": ipv6,
                        "hostname": self_node.get("HostName", ""),
                        "magic_dns": (self_node.get("DNSName") or "").rstrip("."),
                        "peers": sorted(peers, key=lambda x: (not x["online"], x["hostname"])),
                    }
                )
            except (json.JSONDecodeError, ValueError):
                pass

        if not result["ipv4"]:
            fallback = runner.run(["tailscale", "ip", "-4"], timeout=8, check=False)
            for address in fallback.stdout.splitlines() if fallback.returncode == 0 else []:
                try:
                    result["ipv4"] = str(ipaddress.IPv4Address(address.strip()))
                    break
                except ValueError:
                    continue
        serve_res = runner.run(["tailscale", "serve", "status", "--json"], timeout=12, check=False)
        if serve_res.returncode == 0 and serve_res.stdout.strip():
            try:
                serve_json = json.loads(serve_res.stdout)
                result["serve_live"] = serve_json
                live_ports = {int(p) for p in (serve_json.get("TCP") or {}) if str(p).isdigit()}
                managed_ports = {int(s["tailscale_port"]) for s in result["managed_services"] if s.get("enabled", True)}
                result["external_serve_ports"] = sorted(live_ports - managed_ports)
            except json.JSONDecodeError:
                pass

    return result


def install_tailscale(runner: CommandRunner, *, log: Callable[[str], None] | None = None) -> dict[str, Any]:
    codename = _detect_debian_codename()
    with operation_lock("apt"):
        runner.run(["apt-get", "-o", "DPkg::Lock::Timeout=60", "update"], timeout=300, log=log)
        runner.run(
            ["apt-get", "-o", "DPkg::Lock::Timeout=60", "install", "-y", "ca-certificates", "curl"],
            timeout=300,
            log=log,
        )
        runner.run(
            [
                "curl",
                "-fsSL",
                f"https://pkgs.tailscale.com/stable/debian/{codename}.noarmor.gpg",
                "-o",
                "/usr/share/keyrings/tailscale-archive-keyring.gpg",
            ],
            timeout=60,
            log=log,
        )
        runner.run(
            [
                "curl",
                "-fsSL",
                f"https://pkgs.tailscale.com/stable/debian/{codename}.tailscale-keyring.list",
                "-o",
                "/etc/apt/sources.list.d/tailscale.list",
            ],
            timeout=60,
            log=log,
        )
        runner.run(["chmod", "0644", "/usr/share/keyrings/tailscale-archive-keyring.gpg",
                    "/etc/apt/sources.list.d/tailscale.list"], timeout=10)
        runner.run(["apt-get", "-o", "DPkg::Lock::Timeout=60", "update"], timeout=300, log=log)
        runner.run(["apt-get", "-o", "DPkg::Lock::Timeout=60", "install", "-y", "tailscale"], timeout=300, log=log)
        runner.run(["systemctl", "start", "tailscaled.service"], timeout=30, log=log)
    return get_tailscale_status(runner)


def update_tailscale(runner: CommandRunner, *, log: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Safe APT upgrade of tailscale only (rejects plans that mutate unrelated packages)."""
    with operation_lock("apt"):
        runner.run(["apt-get", "-o", "DPkg::Lock::Timeout=60", "update"], timeout=300, log=log)
        sim = runner.run(
            ["apt-get", "-s", "install", "--only-upgrade", "--no-remove", "-y", "tailscale"],
            timeout=60,
            log=log,
        )
        planned = re.findall(r"^Inst (\S+)", sim.stdout, re.M)
        if any(pkg.split(":")[0] != "tailscale" for pkg in planned):
            raise ConflictError("Aktualizacja wymaga zmian innych pakietów. Zaktualizuj je przez aktualizacje systemu.")
        runner.run(
            ["apt-get", "-o", "DPkg::Lock::Timeout=60", "install", "--download-only", "--only-upgrade", "--no-remove", "-y", "tailscale"],
            timeout=300,
            log=log,
        )
        runner.run(
            [
                "apt-get",
                "-o",
                "DPkg::Lock::Timeout=60",
                "-o",
                "Dpkg::Options::=--force-confold",
                "install",
                "--no-download",
                "--only-upgrade",
                "--no-remove",
                "-y",
                "tailscale",
            ],
            timeout=300,
            log=log,
        )
    return get_tailscale_status(runner)


def control_tailscale(runner: CommandRunner, action: str) -> dict[str, Any]:
    """Start/stop/restart daemon or toggle autostart independently; stop NEVER logs out."""
    if action not in ("start", "stop", "restart", "autostart-on", "autostart-off", "logout"):
        raise ValidationError(f"Nieznana akcja Tailscale: {action}")
    with operation_lock("tailscale"):
        if action == "autostart-on":
            runner.run(["systemctl", "enable", "tailscaled.service"], timeout=20)
        elif action == "autostart-off":
            runner.run(["systemctl", "disable", "tailscaled.service"], timeout=20)
        elif action == "logout":
            runner.run(["tailscale", "logout"], timeout=30)
        else:
            runner.run(["systemctl", action, "tailscaled.service"], timeout=60)
    return get_tailscale_status(runner)


def initiate_tailscale_login(runner: CommandRunner) -> dict[str, Any]:
    """Start Tailscale interactive login and return the authentication URL if needed."""
    with operation_lock("tailscale"):
        runner.run(["systemctl", "start", "tailscaled.service"], timeout=30)
        res = runner.run(["tailscale", "up", "--timeout=10s"], timeout=20, merge_stderr=True, check=False)
        url_match = re.search(r"https://login\.tailscale\.com/\S+", res.stdout)
        status = get_tailscale_status(runner)
        return {
            "auth_url": (url_match.group(0) if url_match else status.get("auth_url", "")),
            "connected": status["connected"],
            "output": res.stdout.strip(),
            "status": status,
        }


def build_serve_command(entry: dict[str, Any], *, remove: bool = False) -> list[str]:
    """Build safe argv for `tailscale serve` supporting https, http, tcp and optional path."""
    proto = entry["protocol"]
    ts_port = int(entry["tailscale_port"])
    local_host = entry.get("local_host") or "127.0.0.1"
    local_port = int(entry["local_port"])
    url_path = entry.get("url_path") or ""

    args = ["tailscale", "serve"]
    if not remove:
        args.append("--bg")
    args.append(f"--{proto}={ts_port}")
    if url_path and proto in ("http", "https"):
        args.append(f"--set-path={url_path}")
    if remove:
        args.append("off")
    else:
        target_scheme = "tcp" if proto == "tcp" else "http"
        args.append(f"{target_scheme}://{local_host}:{local_port}")
    return args


def save_serve_service(runner: CommandRunner, payload: dict[str, Any]) -> dict[str, Any]:
    """Add or update a Tailscale Serve service without touching external unmanaged Serve rules."""
    name = require_non_control_str(payload.get("name", ""), "nazwa usługi", max_len=100).strip()
    protocol = str(payload.get("protocol", "https")).lower()
    if protocol not in ("https", "http", "tcp"):
        raise ValidationError("Protokół musi być jednym z: https, http, tcp.")
    ts_port = validate_port(payload.get("tailscale_port"), "port Tailscale")
    local_port = validate_port(payload.get("local_port"), "port lokalny")
    local_host = validate_ip_or_host(payload.get("local_host") or "127.0.0.1", "lokalny adres docelowy")
    url_path = validate_url_path(payload["url_path"]) if payload.get("url_path") else ""
    enabled = bool(payload.get("enabled", True))
    use_funnel = bool(payload.get("funnel", False))

    if use_funnel and not bool(payload.get("acknowledge_public_exposure", False)):
        raise SecurityError(
            "Tailscale Funnel wystawia usługę publicznie w Internecie. Wymagane jawne potwierdzenie ryzyka.",
        )

    with operation_lock("tailscale"):
        # Verify tailscale serve capability on installed CLI version
        help_res = runner.run(["tailscale", "serve", "--help"], timeout=10, check=False)
        if help_res.returncode != 0:
            raise AppError("Zainstalowana wersja Tailscale nie obsługuje polecenia `tailscale serve`.", code="UNSUPPORTED")

        cfg = load_config()
        managed = cfg["tailscale"].get("managed_serve", [])
        key = (protocol, ts_port, url_path)
        existing = next(
            (e for e in managed if (e["protocol"], int(e["tailscale_port"]), e.get("url_path", "")) == key),
            None,
        )

        # Detect port conflicts against external unmanaged rules AND other protocols
        live_res = runner.run(["tailscale", "serve", "status", "--json"], timeout=12, check=False)
        occupied_ports: set[int] = set()
        if live_res.returncode == 0 and live_res.stdout.strip():
            try:
                live_data = json.loads(live_res.stdout)
                occupied_ports = {int(p) for p in (live_data.get("TCP") or {}) if str(p).isdigit()}
            except json.JSONDecodeError:
                pass

        if ts_port in occupied_ports and existing is None and not url_path:
            raise ConflictError(
                f"Port Tailscale {ts_port} jest już używany przez inną (zewnętrzną lub istniejącą) regułę Serve. Nie nadpisano jej.",
            )
        if any(int(e["tailscale_port"]) == ts_port and e["protocol"] != protocol for e in managed):
            raise ConflictError(f"Port {ts_port} jest już zajęty przez inny protokół w konfiguracji Serve.")

        entry = {
            "id": f"{protocol}-{ts_port}-{url_path or 'root'}",
            "name": name,
            "protocol": protocol,
            "tailscale_port": ts_port,
            "local_host": local_host,
            "local_port": local_port,
            "url_path": url_path,
            "enabled": enabled,
            "funnel": use_funnel,
        }

        cmd = build_serve_command(entry, remove=not enabled)
        runner.run(cmd, timeout=30)

        updated_list = [
            e for e in managed if (e["protocol"], int(e["tailscale_port"]), e.get("url_path", "")) != key
        ]
        updated_list.append(entry)
        cfg["tailscale"]["managed_serve"] = updated_list
        save_config(cfg)
        return {"saved": True, "service": entry, "status": get_tailscale_status(runner)}


def remove_serve_service(runner: CommandRunner, payload: dict[str, Any]) -> dict[str, Any]:
    protocol = str(payload.get("protocol", "")).lower()
    ts_port = validate_port(payload.get("tailscale_port"), "port Tailscale")
    url_path = validate_url_path(payload["url_path"]) if payload.get("url_path") else ""
    key = (protocol, ts_port, url_path)

    with operation_lock("tailscale"):
        cfg = load_config()
        managed = cfg["tailscale"].get("managed_serve", [])
        target = next(
            (e for e in managed if (e["protocol"], int(e["tailscale_port"]), e.get("url_path", "")) == key),
            None,
        )
        if target is None:
            raise AppError(
                "Nie znaleziono zarządzanej usługi Tailscale Serve. Zewnętrzne reguły Serve są chronione.",
                code="NOT_FOUND",
            )
        runner.run(build_serve_command(target, remove=True), timeout=30, check=False)
        cfg["tailscale"]["managed_serve"] = [
            e for e in managed if (e["protocol"], int(e["tailscale_port"]), e.get("url_path", "")) != key
        ]
        save_config(cfg)
        return {"removed": True, "service": target}
