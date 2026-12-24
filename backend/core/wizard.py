"""First-run wizard environment audit, existing installation detection, and doctor diagnostics."""
from __future__ import annotations

import json
import socket
from typing import Any

from ..apps.manager import list_apps_status
from ..docker.manager import get_docker_status, list_containers
from ..nginx.manager import get_dashboard_status
from ..samba.manager import get_samba_status
from ..seafile.manager import diagnose_onlyoffice_integration
from ..storage.detector import detect_storage
from ..storage.guard import verify_mount_guard
from ..storage.recovery import analyze_recovery_state
from ..system.manager import get_system_overview
from ..tailscale.manager import get_tailscale_status
from .config import load_config, save_config
from .runner import CommandRunner

WATCHED_PORTS = (80, 445, 2283, 6233, 8080, 9090)


def detect_port_listeners(runner: CommandRunner) -> dict[int, list[str]]:
    """Detect listening TCP sockets on standard server ports via `ss -tlnp`."""
    res = runner.run(["ss", "-tlnp"], timeout=10, check=False)
    listeners: dict[int, list[str]] = {}
    if res.returncode != 0:
        return listeners
    for line in res.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 4:
            continue
        local_addr = parts[3]
        port_str = local_addr.rsplit(":", 1)[-1]
        if port_str.isdigit():
            port = int(port_str)
            if port in WATCHED_PORTS:
                proc = parts[5] if len(parts) > 5 else "unknown"
                listeners.setdefault(port, []).append(proc)
    return listeners


def check_internet_connectivity(timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection(("deb.debian.org", 443), timeout=timeout):
            return True
    except OSError:
        return False


def detect_wizard_state(runner: CommandRunner) -> dict[str, Any]:
    """
    Comprehensive system detection for the First-Run / Import / Recovery Wizard (Sections 6, 20, 26).
    Never assumes the host is empty and never mutates disks or services.
    """
    cfg = load_config()
    sys_info = get_system_overview(runner)
    storage = detect_storage(runner, include_smart=False)
    guard = verify_mount_guard(runner, check_writable=False, raise_on_error=False)
    recovery = analyze_recovery_state(runner)
    docker = get_docker_status(runner)
    containers = list_containers(runner, include_stats=False) if docker["running"] else {"containers": []}
    samba = get_samba_status(runner)
    tailscale = get_tailscale_status(runner)
    dashboard = get_dashboard_status(runner)
    ports = detect_port_listeners(runner)

    missing_deps = []
    for pkg, binary in (
        ("docker", "docker"),
        ("nginx", "nginx"),
        ("samba", "smbd"),
        ("tailscale", "tailscale"),
        ("smartmontools", "smartctl"),
    ):
        if not runner.which(binary):
            missing_deps.append(pkg)

    has_existing_data = bool(
        recovery.get("ready")
        and (
            recovery["apps"]["immich"]["data_found"]
            or recovery["apps"]["seafile"]["data_found"]
            or recovery.get("portable_config_found")
        )
    )
    has_existing_containers = len(containers.get("containers") or []) > 0

    if has_existing_data and not has_existing_containers:
        recommended_mode = "recovery_after_reinstall"
    elif has_existing_containers:
        recommended_mode = "import_existing"
    else:
        recommended_mode = "fresh_install"

    return {
        "recommended_mode": recommended_mode,
        "wizard": cfg["wizard"],
        "system": sys_info,
        "internet_online": check_internet_connectivity(),
        "missing_dependencies": missing_deps,
        "storage": {
            "guard": guard,
            "non_system_disks": [d for d in storage["disks"] if not d["is_system_disk"]],
            "non_system_partitions": [p for p in storage["partitions"] if not p["is_system_disk"]],
            "warnings": storage["warnings"],
        },
        "recovery": recovery,
        "docker": docker,
        "existing_containers_count": len(containers.get("containers") or []),
        "samba_installed": samba["service"]["installed"],
        "tailscale_installed": tailscale["installed"],
        "ssh_installed": bool(runner.which("sshd")),
        "nginx_installed": dashboard["nginx_installed"],
        "dashboard_published": dashboard["published"] and dashboard["nginx_running"] and dashboard["config"]["enabled"],
        "port_listeners": ports,
    }


def update_wizard_progress(payload: dict[str, Any]) -> dict[str, Any]:
    cfg = load_config()
    if "completed" in payload:
        cfg["wizard"]["completed"] = bool(payload["completed"])
    if isinstance(payload.get("completed_steps"), list):
        cfg["wizard"]["completed_steps"] = [str(s) for s in payload["completed_steps"][:30]]
    if isinstance(payload.get("skipped_steps"), list):
        cfg["wizard"]["skipped_steps"] = [str(s) for s in payload["skipped_steps"][:30]]
    if payload.get("last_mode") in ("fresh_install", "import_existing", "recovery_after_reinstall"):
        cfg["wizard"]["last_mode"] = payload["last_mode"]
    save_config(cfg)
    return cfg["wizard"]


def run_doctor(runner: CommandRunner) -> dict[str, Any]:
    """Run holistic diagnostics across all subsystems."""
    checks: list[dict[str, Any]] = []

    def add(cat: str, name: str, ok: bool, detail: str, severity: str = "error") -> None:
        checks.append(
            {
                "category": cat,
                "name": name,
                "ok": ok,
                "status": "ok" if ok else severity,
                "detail": detail,
            }
        )

    # 1. Mount Guard
    guard = verify_mount_guard(runner, check_writable=True, raise_on_error=False)
    add(
        "storage",
        f"Mount Guard ({guard['mount_point']})",
        guard["ok"],
        "Zamontowano poprawny dysk danych" if guard["ok"] else "; ".join(guard["errors"]),
        severity="error",
    )

    # 2. Docker & Compose v2
    dk = get_docker_status(runner)
    add(
        "docker",
        "Docker CE & Compose v2",
        dk["installed"] and dk["running"] and dk["compose_v2"],
        f"{dk['version']} | {dk['compose_version']}" if dk["running"] else f"Stan: {dk['daemon_state']}",
        severity="warning",
    )

    # 3. Apps
    for app in list_apps_status(runner):
        add(
            "apps",
            f"Aplikacja {app['display_name']}",
            app["install_state"] in ("running", "stopped", "not_installed_clean"),
            f"Stan: {app['install_state']}, zewnętrzny Compose" if app.get("external") else
            f"Stan: {app['install_state']}, autostart: {'ON' if app['autostart'] else 'OFF'}",
            severity="warning" if app["install_state"] != "storage_unavailable" else "error",
        )

    # 4. Seafile <-> OnlyOffice integration (if seafile installed)
    cfg = load_config()
    if cfg["apps"]["seafile"].get("installed"):
        oo_diag = diagnose_onlyoffice_integration(runner)
        for c in oo_diag["checks"]:
            add("seafile_onlyoffice", c["label"], c["ok"], c["detail"], severity="warning")

    # 5. Samba testparm
    if runner.which("testparm"):
        tp = runner.run(["testparm", "-s"], timeout=15, check=False)
        add("samba", "Walidacja konfiguracji Samba (testparm)", tp.returncode == 0, "Poprawna" if tp.returncode == 0 else tp.stderr.strip(), severity="warning")

    # 6. nginx -t
    if runner.which("nginx"):
        nt = runner.run(["nginx", "-t"], timeout=15, check=False)
        add("nginx", "Walidacja konfiguracji nginx (nginx -t)", nt.returncode == 0, "Poprawna" if nt.returncode == 0 else nt.stderr.strip(), severity="error")

    # 7. Tailscale
    ts = get_tailscale_status(runner)
    if ts["installed"]:
        add(
            "tailscale",
            "Połączenie Tailscale",
            ts["connected"],
            f"{ts['backend_state']} | IPv4: {ts['ipv4'] or 'brak'} | MagicDNS: {ts['magic_dns'] or 'brak'}",
            severity="warning",
        )

    return {
        "ok": all(c["status"] != "error" for c in checks),
        "summary": {
            "total": len(checks),
            "passed": sum(1 for c in checks if c["ok"]),
            "warnings": sum(1 for c in checks if c["status"] == "warning"),
            "errors": sum(1 for c in checks if c["status"] == "error"),
        },
        "checks": checks,
    }
