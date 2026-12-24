"""Docker CE installation, container grouping, metrics, and safe container controls."""
from __future__ import annotations

import json
import re
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Callable

from ..core.files import atomic_write_text
from ..core.errors import AppError, SecurityError, ConflictError
from ..core.config import load_config
from ..storage.guard import verify_mount_guard
from ..core.locks import operation_lock
from ..core.runner import CommandRunner
from ..core.validation import validate_container_name, redact_secrets


def get_docker_status(runner: CommandRunner) -> dict[str, Any]:
    """Return Docker engine, Compose v2 availability, and daemon state."""
    installed = bool(runner.which("docker"))
    version = ""
    compose_version = ""
    daemon_state = "not-installed"
    autostart = False

    if installed:
        ver_res = runner.run(["docker", "--version"], timeout=10, check=False)
        if ver_res.returncode == 0:
            version = ver_res.stdout.strip()
        comp_res = runner.run(["docker", "compose", "version"], timeout=10, check=False)
        if comp_res.returncode == 0:
            compose_version = comp_res.stdout.strip()
        sys_res = runner.run(
            ["systemctl", "show", "docker.service", "--property=ActiveState,UnitFileState"],
            timeout=10,
            check=False,
        )
        props = dict(line.split("=", 1) for line in sys_res.stdout.splitlines() if "=" in line)
        daemon_state = props.get("ActiveState", "unknown")
        autostart = props.get("UnitFileState", "") == "enabled"

    return {
        "installed": installed,
        "version": version,
        "compose_v2": bool(compose_version),
        "compose_version": compose_version,
        "daemon_state": daemon_state,
        "running": daemon_state == "active",
        "autostart": autostart,
    }


def _detect_debian_codename() -> str:
    os_release = Path("/etc/os-release")
    if os_release.is_file():
        for line in os_release.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("VERSION_CODENAME="):
                return line.split("=", 1)[1].strip().strip('"')
    return "trixie"


def ensure_docker(runner, log):
    """Provision a clean Debian host, leaving a working engine and plugin intact."""
    with operation_lock("apt"):
        status = get_docker_status(runner)
        if not status["installed"]:
            log("Pobieranie Docker Engine i wtyczki Compose ze stabilnego repozytorium Docker…")
            status = install_docker(runner, log=log)
        elif not status["compose_v2"]:
            log("Instalowanie brakującego polecenia docker compose…")
            runner.run(["apt-get", "update"], timeout=300, log=log)
            # Debian packages the CLI plugin as docker-compose, Docker CE as docker-compose-plugin.
            ce = runner.run(["dpkg-query", "-W", "-f=${db:Status-Status}", "docker-ce-cli"],
                            check=False, timeout=15).stdout.strip() == "installed"
            runner.run(["apt-get", "install", "-y", "--no-remove",
                        "docker-compose-plugin" if ce else "docker-compose"], timeout=600, log=log)
            status = get_docker_status(runner)
        if not status["compose_v2"] or not status["running"]:
            raise AppError("Sprawdź usługę Docker i polecenie docker compose w zakładce Kontenery Docker.")
        log("Wykryto " + status["compose_version"])


def install_docker(
    runner: CommandRunner,
    *,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Install the stable Docker Engine and Compose plugin packages from Docker APT."""
    with operation_lock("apt"):
        if log:
            log("Instalacja zależności repozytorium APT (ca-certificates, curl)…")
        runner.run(["apt-get", "-o", "DPkg::Lock::Timeout=60", "update"], timeout=300, log=log)
        runner.run(
            ["apt-get", "-o", "DPkg::Lock::Timeout=60", "install", "-y", "--no-remove", "ca-certificates", "curl", "gnupg"],
            timeout=300,
            log=log,
        )
        runner.run(["install", "-m", "0755", "-d", "/etc/apt/keyrings"], timeout=15, log=log)
        arch = runner.run(["dpkg", "--print-architecture"], timeout=10).stdout.strip() or "amd64"
        codename = _detect_debian_codename()
        sources_content = (
            "Types: deb\n"
            "URIs: https://download.docker.com/linux/debian\n"
            f"Suites: {codename}\n"
            "Components: stable\n"
            f"Architectures: {arch}\n"
            "Signed-By: /etc/apt/keyrings/docker.asc\n"
        )
        source = Path("/etc/apt/sources.list.d/docker.sources")
        if source.exists() and source.read_text() != sources_content:
            raise ConflictError("Zachowano istniejące repozytorium Docker. Sprawdź jego konfigurację.")
        key = Path("/etc/apt/keyrings/docker.asc")
        signing_key = runner.run(["curl", "-fsSL", "https://download.docker.com/linux/debian/gpg"],
                                 timeout=60).stdout
        if not signing_key.startswith("-----BEGIN PGP PUBLIC KEY BLOCK-----"):
            raise AppError("Serwer nie zwrócił klucza repozytorium Dockera.")
        atomic_write_text(key, signing_key, mode=0o644)
        atomic_write_text(source, sources_content, mode=0o644)
        if log:
            log(f"Dodano oficjalne repozytorium Docker dla Debian ({codename}, {arch}).")
        runner.run(["apt-get", "-o", "DPkg::Lock::Timeout=60", "update"], timeout=300, log=log)
        runner.run(
            [
                "apt-get",
                "-o",
                "DPkg::Lock::Timeout=60",
                "install",
                "-y",
                "--no-remove",
                "docker-ce",
                "docker-ce-cli",
                "containerd.io",
                "docker-buildx-plugin",
                "docker-compose-plugin",
            ],
            timeout=600,
            log=log,
        )
        runner.run(["systemctl", "enable", "--now", "docker.service"], timeout=60, log=log)
    return get_docker_status(runner)


def _classify_container_app(name: str, labels: dict[str, str]) -> str:
    app_label = labels.get("com.server-manager.app", "")
    if app_label:
        return app_label
    project = (labels.get("com.docker.compose.project") or "").lower()
    lower = name.lower()
    if "immich" in project or lower.startswith("immich"):
        return "immich"
    if "seafile" in project or "onlyoffice" in project or lower.startswith("seafile") or "onlyoffice" in lower:
        return "seafile"
    return "external"


def _fetch_container_stats(runner: CommandRunner) -> dict[str, dict[str, str]]:
    res = runner.run(
        ["docker", "stats", "--no-stream", "--format", "{{json .}}"],
        timeout=15,
        check=False,
    )
    stats: dict[str, dict[str, str]] = {}
    if res.returncode != 0:
        return stats
    for line in res.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
            name = (item.get("Name") or "").lstrip("/")
            if name:
                stats[name] = {
                    "cpu_percent": item.get("CPUPerc", "0.00%"),
                    "mem_usage": item.get("MemUsage", ""),
                    "mem_percent": item.get("MemPerc", "0.00%"),
                    "net_io": item.get("NetIO", ""),
                    "block_io": item.get("BlockIO", ""),
                }
        except json.JSONDecodeError:
            continue
    return stats


def _fetch_image_sizes(runner: CommandRunner) -> dict[str, str]:
    res = runner.run(
        ["docker", "images", "--format", "{{.Repository}}:{{.Tag}}|{{.ID}}|{{.Size}}"],
        timeout=15,
        check=False,
    )
    sizes: dict[str, str] = {}
    if res.returncode != 0:
        return sizes
    for line in res.stdout.splitlines():
        parts = line.split("|")
        if len(parts) == 3:
            sizes[parts[0]] = parts[2]
            sizes[parts[1]] = parts[2]
    return sizes


def image_version(image: str, labels: dict[str, str]) -> str:
    """Prefer the configured tag over inherited base OS version labels."""
    leaf = image.partition("@")[0].rsplit("/", 1)[-1]
    repo, _, tag = leaf.partition(":")
    if repo == "immich-server":
        version = labels.get("org.opencontainers.image.version") or ""
        if re.fullmatch(r"v?\d+\.\d+\.\d+", version):
            return version
    return tag if repo != "sha256" else ""


def list_containers(runner: CommandRunner, *, include_stats: bool = True) -> dict[str, Any]:
    """Return all Docker containers grouped by application with managed vs external tagging."""
    status = get_docker_status(runner)
    if not status["running"]:
        return {"docker": status, "containers": [], "groups": {"immich": [], "seafile": [], "external": []}}

    ids_res = runner.run(["docker", "ps", "-aq"], timeout=15, check=False)
    ids = ids_res.stdout.split()
    if not ids:
        return {"docker": status, "containers": [], "groups": {"immich": [], "seafile": [], "external": []}}

    insp_res = runner.run(["docker", "inspect", *ids], timeout=25)
    inspected = json.loads(insp_res.stdout or "[]")
    stats_map = _fetch_container_stats(runner) if include_stats else {}
    image_sizes = _fetch_image_sizes(runner)

    containers: list[dict[str, Any]] = []
    groups: dict[str, list[dict[str, Any]]] = {"immich": [], "seafile": [], "external": []}

    for raw in inspected:
        name = raw.get("Name", "").lstrip("/")
        config = raw.get("Config") or {}
        labels = config.get("Labels") or {}
        state = raw.get("State") or {}
        net = raw.get("NetworkSettings") or {}
        host_cfg = raw.get("HostConfig") or {}
        image = config.get("Image", "")
        app_group = _classify_container_app(name, labels)
        managed = labels.get("com.server-manager.managed") == "true" and labels.get("com.server-manager.app") == app_group

        ports_summary: list[str] = []
        for cport, bindings in (net.get("Ports") or {}).items():
            if bindings:
                for b in bindings:
                    hip = b.get("HostIp") or "0.0.0.0"
                    ports_summary.append(f"{hip}:{b.get('HostPort')}→{cport}")
            else:
                ports_summary.append(cport)

        mounts_summary = [
            {
                "type": m.get("Type", ""),
                "source": m.get("Source", ""),
                "destination": m.get("Destination", ""),
                "rw": bool(m.get("RW", True)),
            }
            for m in (raw.get("Mounts") or [])
        ]

        stat = stats_map.get(name, {})
        entry = {
            "id": (raw.get("Id") or "")[:12],
            "name": name,
            "image": image,
            "image_tag": image_version(image, labels),
            "image_size": image_sizes.get(image) or image_sizes.get((raw.get("Image") or "")[7:19], ""),
            "status": state.get("Status", "unknown"),
            "running": bool(state.get("Running", False)),
            "started_at": state.get("StartedAt", ""),
            "health": (state.get("Health") or {}).get("Status", "none"),
            "restart_policy": (host_cfg.get("RestartPolicy") or {}).get("Name", "no"),
            "ports": ports_summary,
            "networks": sorted((net.get("Networks") or {}).keys()),
            "volumes": mounts_summary,
            "compose_project": labels.get("com.docker.compose.project", ""),
            "compose_service": labels.get("com.docker.compose.service", ""),
            "compose_working_dir": labels.get("com.docker.compose.project.working_dir", ""),
            "app_group": app_group,
            "managed": managed,
            "cpu_percent": stat.get("cpu_percent", ""),
            "mem_usage": stat.get("mem_usage", ""),
            "mem_percent": stat.get("mem_percent", ""),
        }
        containers.append(entry)
        groups.setdefault(app_group, []).append(entry)

    containers.sort(key=lambda c: (c["app_group"], c["name"]))
    return {"docker": status, "containers": containers, "groups": groups}


def check_project_ownership(runner: CommandRunner, app: str, *, installing: bool = False) -> None:
    """Never adopt an existing Compose project implicitly by its name."""
    ids = runner.run(["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={app}"], timeout=20).stdout.split()
    if not ids:
        return
    if installing:
        raise ConflictError(f"Istnieją już kontenery projektu {app}. Najpierw sprawdź ich konfigurację w zakładce Docker.")
    records = json.loads(runner.run(["docker", "inspect", *ids], timeout=30).stdout)
    if len(records) != len(ids):
        raise ConflictError("Nie udało się potwierdzić własności kontenerów.")
    for item in records:
        labels = item.get("Config", {}).get("Labels") or {}
        if labels.get("com.server-manager.managed") != "true" or labels.get("com.server-manager.app") != app:
            raise ConflictError(f"Projekt {app} zawiera kontenery spoza wtyczki. Operacja zablokowana.")


def container_action(runner: CommandRunner, name: str, action: str) -> dict[str, Any]:
    """Start, stop, or restart a single container safely."""
    cname = validate_container_name(name)
    if action not in ("start", "stop", "restart"):
        raise SecurityError(f"Niedozwolona akcja na kontenerze: {action}.")
    with operation_lock("docker"), operation_lock("storage"):
        records = json.loads(runner.run(["docker", "inspect", "--type", "container", cname], timeout=20).stdout)
        if len(records) != 1:
            raise ConflictError("Nie można jednoznacznie ustalić kontenera.")
        record = records[0]
        labels = (record.get("Config") or {}).get("Labels") or {}
        group = _classify_container_app(record["Name"].lstrip("/"), labels)
        source_root = Path(load_config()["storage"]["mount_point"]).resolve()
        uses_archive = any(Path(m["Source"]).resolve().is_relative_to(source_root)
                           for m in record.get("Mounts", []) if m.get("Source"))
        if action != "stop" and (uses_archive or group in ("immich", "seafile")):
            verify_mount_guard(runner, app=group)
        with operation_lock(group) if group in ("immich", "seafile") else nullcontext():
            runner.run(["docker", action, record["Id"]], timeout=120)
    return {"container": cname, "action": action, "ok": True}


def container_logs(runner: CommandRunner, name: str, *, tail: int = 200) -> dict[str, Any]:
    cname = validate_container_name(name)
    safe_tail = max(10, min(2000, int(tail)))
    res = runner.run(
        ["docker", "logs", "--timestamps", "--tail", str(safe_tail), cname],
        timeout=30,
        merge_stderr=True,
        check=False,
    )
    if res.returncode != 0:
        raise AppError(f"Nie udało się pobrać logów kontenera {cname}: {res.stdout.strip()}", code="DOCKER_LOGS_ERROR")
    return {"container": cname, "logs": redact_secrets(res.stdout)}


def container_details(runner: CommandRunner, name: str) -> dict[str, Any]:
    """Return redacted inspect metadata (environment variable secrets masked)."""
    cname = validate_container_name(name)
    res = runner.run(["docker", "inspect", cname], timeout=15)
    data = json.loads(res.stdout or "[]")
    if not data:
        raise AppError(f"Nie znaleziono kontenera {cname}.", code="NOT_FOUND")
    item = data[0]
    raw_env = (item.get("Config") or {}).get("Env") or []
    safe_env = []
    for kv in raw_env:
        if "=" in kv:
            k, v = kv.split("=", 1)
            if any(tok in k.upper() for tok in ("PASS", "PWD", "SECRET", "JWT", "TOKEN", "KEY", "URI", "URL")):
                safe_env.append(f"{k}=[REDACTED]")
            else:
                safe_env.append(kv)
        else:
            safe_env.append(kv)
    return {
        "name": cname,
        "id": item.get("Id", ""),
        "image": (item.get("Config") or {}).get("Image", ""),
        "created": item.get("Created", ""),
        "state": item.get("State", {}),
        "restart_policy": (item.get("HostConfig") or {}).get("RestartPolicy", {}),
        "mounts": item.get("Mounts", []),
        "networks": list(((item.get("NetworkSettings") or {}).get("Networks") or {}).keys()),
        "ports": (item.get("NetworkSettings") or {}).get("Ports", {}),
        "labels": (item.get("Config") or {}).get("Labels", {}),
        "env": safe_env,
    }
