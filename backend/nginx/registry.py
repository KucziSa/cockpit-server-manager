"""Public link metadata. Never expose raw Docker, nginx or tailnet responses."""
from pathlib import Path
import json
import re
from urllib.parse import urlsplit

from ..core.config import load_config
from ..core.files import atomic_write_json
from ..core.locks import operation_lock
from ..core.validation import validate_port, validate_url_path
from ..tailscale.manager import get_tailscale_status


def _public_ports(runner, cfg):
    ports = {app: int(cfg["apps"][app]["port"]) for app in ("immich", "seafile")}
    ports["cockpit"] = 9090
    if runner.which("docker"):
        binding = runner.run(["docker", "port", "immich_server", "2283/tcp"], check=False, timeout=8)
        for line in binding.stdout.splitlines():
            if binding.returncode == 0 and line.startswith(("0.0.0.0:", "[::]:")):
                ports["immich"] = validate_port(line.rsplit(":", 1)[1])
                break
    if runner.which("nginx"):
        sites = runner.run(["nginx", "-T"], check=False, timeout=12)
        if not sites.returncode:
            matches = set()
            for block in re.split(r"(?m)^\s*server\s*\{", sites.stdout)[1:]:
                if re.search(r"(?m)^\s*proxy_pass\s+http://127\.0\.0\.1:18080[/;]", block):
                    matches.update(map(int, re.findall(r"(?m)^\s*listen\s+(\d+)(?=;|\s+default_server;)", block)))
            if len(matches) == 1:
                ports["seafile"] = validate_port(matches.pop())
    if runner.which("systemctl"):
        listen = runner.run(["systemctl", "show", "cockpit.socket", "--property=Listen", "--value"], timeout=8, check=False)
        found = re.search(r":(\d+) \(Stream\)", listen.stdout)
        if found:
            ports["cockpit"] = validate_port(found[1])
    return ports


def _remote_urls(ts):
    dns = ts.get("magic_dns", "").lower()
    if not ts.get("connected") or not re.fullmatch(r"[a-z0-9.-]+\.ts\.net", dns):
        return {}
    routes = {}
    live = ts.get("serve_live") or {}
    for key, web in (live.get("Web") or {}).items():
        host, _, port = key.rpartition(":")
        if host.lower() != dns or not port.isdecimal() or not (live.get("TCP", {}).get(port) or {}).get("HTTPS"):
            continue
        for path, handler in (web.get("Handlers") or {}).items():
            try:
                proxy = urlsplit(handler.get("Proxy") or "")
                if proxy.hostname not in ("127.0.0.1", "localhost", "::1") or not proxy.port:
                    continue
                route = validate_url_path(path or "/")
                if "?" in route or "#" in route or route.startswith("//"):
                    continue
                endpoint = dns if port == "443" else f"{dns}:{validate_port(port)}"
                url = f"https://{endpoint}{route}"
                if proxy.port not in routes or port == "443":
                    routes[proxy.port] = url
            except (ValueError, TypeError):
                continue
    return routes


def build_registry(runner, cfg):
    ports = _public_ports(runner, cfg)
    urls = _remote_urls(get_tailscale_status(runner)) if runner.which("tailscale") else {}
    result = {}
    for button in cfg["dashboard"]["buttons"]:
        if not button.get("visible", True):
            continue
        key = button["id"]
        port = ports.get(key, button["local_port"]) if button.get("auto_port", False) else button["local_port"]
        result[key] = {"port": validate_port(port), "remote": urls.get(port, "")}
    return result


def sync_registry(runner, webroot: Path):
    with operation_lock("nginx"):
        cfg = load_config()
        if not cfg["dashboard"]["enabled"] or not (webroot / "index.html").is_file():
            return {"published": False}
        path = webroot / "services.json"
        registry = build_registry(runner, cfg)
        text = json.dumps(registry, ensure_ascii=False, indent=2) + "\n"
        if not path.exists() or path.read_text() != text:
            atomic_write_json(path, registry, mode=0o644)
        return {"published": True, "services": registry}
