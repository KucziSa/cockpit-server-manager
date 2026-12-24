"""Nginx welcome dashboard configurator, dynamic LAN/Tailscale URLs, and nginx -t rollback."""
from __future__ import annotations

import hashlib
import html
import re
import socket
import time
from urllib.parse import urlsplit
from .registry import sync_registry
from pathlib import Path
from typing import Any

from ..core.config import get_plugin_root, default_config, get_backup_dir, load_config, save_config, sync_portable_manifest
from ..core.errors import AppError, ValidationError
from ..core.files import atomic_write_text, backup_file, ensure_dir
from ..core.locks import operation_lock
from ..core.runner import CommandRunner
from ..core.validation import require_non_control_str, validate_port, validate_url_path
from ..storage.guard import verify_mount_guard

DASHBOARD_WEBROOT = Path("/var/www/server-manager")
DASHBOARD_SITE_NAME = "server-manager-dashboard.conf"

ICONS_SVG = {
    "folder": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"/></svg>',
    "photo": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="1.8"/><path d="m4 17 5-5 4 3 3-5 4 7"/></svg>',
    "terminal": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="m7 9 3 3-3 3m5 0h5"/></svg>',
    "globe": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/></svg>',
    "server": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="3" y="4" width="18" height="6" rx="2"/><rect x="3" y="14" width="18" height="6" rx="2"/></svg>',
    "shield": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6l-8-3Z"/></svg>',
}


def render_dashboard_nginx_conf(port: int = 80, webroot: Path = DASHBOARD_WEBROOT) -> str:
    system_name = socket.gethostname().lower()
    hostname = system_name.split(".")[0]
    local = f"{hostname}.local" if re.fullmatch(r"[a-z0-9-]+", hostname) else "localhost"
    magic = rf"~^{hostname}[.][a-z0-9-]+[.]ts[.]net$" if local != "localhost" else ""
    if local == system_name:
        local = hostname if hostname != system_name else ""
    return f"""# Managed by server-manager (strona startowa)
server {{
    listen {port};
    listen [::]:{port};
    server_name $hostname {local} {magic} ~^[0-9.]+$ ~^\\[[0-9a-f:]+\\]$;
    root {webroot};
    index index.html;
    server_tokens off;
    add_header X-Content-Type-Options nosniff always;
    add_header Referrer-Policy same-origin always;
    add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'self'" always;
    location / {{
        try_files $uri $uri/ =404;
    }}
}}
"""


def _landscape():
    """Deterministic artwork, inlined so the exported page works offline."""
    import random
    rng = random.Random(42)
    scene = (get_plugin_root() / "templates/dashboard/alps.svg").read_text(encoding="utf-8")
    stars = "".join(f'<circle cx="{rng.randrange(760)}" cy="{rng.randrange(360)}" r="{rng.choice([.6,1,1.4])}"/>'
                    for _ in range(90))
    def forest(side):
        trees = []
        for x in range(-10, 781, 5):
            y = (710 + .62*x - .00022*x*x) if side == 1 else (992 + .13*x - .00052*x*x)
            scale = (.2 + rng.random()*.92) * (1.3-x/700 if side == 1 else .27+x/680)
            trees.append(f'<use href="#pine" transform="translate({x} {round(y)}) scale({scale:.2f})"/>')
        return "".join(trees)
    return scene.replace("STARS", stars).replace("TREES1", forest(1)).replace("TREES2", forest(2))


def render_dashboard_html(dashboard: dict[str, Any]) -> str:
    """Render lightweight, CSP-compliant static welcome page with dynamic LAN/Tailscale links."""
    server_name = html.escape(dashboard.get("server_name") or "Domowy Serwer")
    title = html.escape(dashboard.get("title") or "Wszystko u siebie.")
    subtitle = html.escape(dashboard.get("subtitle") or "")
    logo = html.escape((dashboard.get("logo_text") or "S")[:4])
    buttons = sorted(
        [b for b in (dashboard.get("buttons") or []) if b.get("visible", True)],
        key=lambda b: int(b.get("order", 99)),
    )

    cards_html: list[str] = []
    for btn in buttons:
        bid = html.escape(str(btn.get("id", "app")))
        bname = html.escape(str(btn.get("name", "Aplikacja")))
        bcat = html.escape(str(btn.get("category", "USŁUGA")))
        bdesc = html.escape(str(btn.get("description", "")))
        icon_svg = ICONS_SVG.get(str(btn.get("icon", "globe")), ICONS_SVG["globe"])
        local_port = int(btn.get("local_port", 80))
        local_scheme = "https" if btn.get("local_scheme") == "https" else "http"
        local_path = html.escape(str(btn.get("local_path") or "/"))
        route = html.escape(str(btn.get("route") or "auto"))
        remote_url = html.escape(str(btn.get("remote_url") or ""))
        cards_html.append(
            f'<a class="card" data-card-id="{bid}" data-route="{route}" data-local-scheme="{local_scheme}" '
            f'data-local-port="{local_port}" data-local-path="{local_path}" '
            f'data-blank="{int(bool(btn.get("new_tab")))}" data-remote-url="{remote_url}" href="#">'
            f'<span class="symbol">{icon_svg}</span>'
            f'<span class="info"><span class="cat">{bcat}</span><strong>{bname}</strong>'
            f'<span class="desc">{bdesc}</span><span class="port">:{local_port}</span></span>'
            '<svg class="arrow" viewBox="0 0 28 28" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">'
            '<path d="M5 23 23 5M6 5h17v17"/></svg>'
            f"</a>"
        )

    return f"""<!doctype html>
<html lang="pl" data-default-theme="{html.escape(str(dashboard.get('theme') or 'system'))}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{server_name}</title>
  <link rel="stylesheet" href="dashboard.css?v=alpy2">
  <script defer src="dashboard.js?v=alpy1"></script>
</head>
<body>
  <main class="shell">
    <aside class="landscape">
      {_landscape()}
      <div class="clock"><time id="clock"></time><span id="date"></span></div>
    </aside>
    <div class="desk">
    <header class="topbar">
      <div class="brand"><span class="mark">{logo}</span><span>{server_name}</span></div>
      <div class="controls">
        <span class="badge" id="access-mode">LAN</span>
        <select id="theme-select" aria-label="Motyw">
          <option value="system">Systemowy</option>
          <option value="light">Jasny</option>
          <option value="dark">Ciemny</option>
          <option value="gradient">Gradient</option>
        </select>
      </div>
    </header>
    <section class="hero">
      <h1>{title}</h1>
      <p>{subtitle}</p>
    </section>
    <div class="section-title"><span>Aplikacje</span><span>{len(buttons):02d}</span></div>
    <nav class="grid" aria-label="Aplikacje serwera">
      {"".join(cards_html)}
    </nav>
    </div>
  </main>
</body>
</html>
"""


DASHBOARD_CSS = (get_plugin_root() / "templates/dashboard/portal.css").read_text(encoding="utf-8")

DASHBOARD_JS = """
(() => {
  const host = window.location.hostname;
  const tick = () => {
    const now = new Date();
    document.getElementById('clock').textContent = now.toLocaleTimeString('pl-PL',{hour:'2-digit',minute:'2-digit'});
    document.getElementById('date').textContent = now.toLocaleDateString('pl-PL',{weekday:'long',day:'numeric',month:'long'});
  };
  tick();
  setInterval(tick, 10000);
  const isHttps = window.location.protocol === 'https:';
  const isTailscale = host.startsWith('[fd7a:115c:a1e0:') || host.endsWith('.ts.net') || /^100\\.(6[4-9]|[7-9]\\d|1[01]\\d|12[0-7])\\./.test(host);
  const modeEl = document.getElementById('access-mode');
  if (modeEl) modeEl.textContent = isTailscale ? (isHttps ? 'Tailscale HTTPS' : 'Tailscale') : 'LAN';

  function refreshLinks(services) {
    for (const card of document.querySelectorAll('[data-card-id]')) {
      const current = services[card.dataset.cardId] || {};
      const remote = card.dataset.remoteUrl || current.remote;
      const port = current.port || card.dataset.localPort;
      const target = new URL(window.location.href);
      target.protocol = card.dataset.localScheme + ':';
      target.port = port;
      target.pathname = card.dataset.localPath || '/';
      target.search = '';
      target.hash = '';
      const mode = card.dataset.route;
      const useRemote = mode === 'custom' || mode === 'tailscale' || (mode === 'auto' && isTailscale && isHttps);
      const dest = useRemote && remote ? new URL(remote) : target;
      if (!['https:', 'http:'].includes(dest.protocol)) continue;
      card.href = dest.href;
      if (card.dataset.blank === '1') {
        card.target = '_blank';
        card.rel = 'noopener noreferrer';
      }
      card.querySelector('.port').textContent = dest.host;
    }
  }
  async function sync() {
    try {
      const response = await fetch('services.json', {cache:'no-store'});
      if (response.ok) refreshLinks(await response.json());
    } catch { /* use last known links offline */ }
  }
  refreshLinks({});
  sync();
  setInterval(sync, 30000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) sync(); });

  const key = 'sm-dashboard-theme';
  const select = document.getElementById('theme-select');
  const media = window.matchMedia('(prefers-color-scheme: light)');
  let choice = document.documentElement.dataset.defaultTheme || 'system';
  try { choice = localStorage.getItem(key) || choice; } catch {}
  const apply = () => {
    const eff = choice === 'system' ? (media.matches ? 'light' : 'dark') : choice;
    document.documentElement.dataset.theme = eff;
  };
  apply();
  media.addEventListener('change', apply);
  if (select) {
    select.value = choice;
    select.addEventListener('change', () => {
      choice = select.value;
      try { localStorage.setItem(key, choice); } catch {}
      apply();
    });
  }
})();
""".strip() + "\n"


# Exact original static site only. Never disable a user-edited reverse proxy.
LEGACY_SHA256 = "2a054ca7c9a34d476182e038d5388fc69f24f5e909d6c5a24da49bbbebfd5441"


LEGACY_MULTILINE_SHA256 = "7b66092ea910946eba22ae4d6f288ce0b14880539c3eccd43466c79c12a3bb72"


def _legacy_site(available, enabled):
    site = available / "lenovo-panel"
    link = enabled / "lenovo-panel"
    if not site.is_file() or site.is_symlink() or not link.is_symlink() or link.resolve() != site.resolve():
        return False
    return hashlib.sha256(site.read_bytes()).hexdigest() in (LEGACY_SHA256, LEGACY_MULTILINE_SHA256)


def get_dashboard_status(runner: CommandRunner) -> dict[str, Any]:
    cfg = load_config()["dashboard"]
    nginx_installed = bool(runner.which("nginx"))
    running = False
    if nginx_installed:
        res = runner.run(["systemctl", "is-active", "nginx.service"], timeout=10, check=False)
        running = res.stdout.strip() == "active"
    return {
        "nginx_installed": nginx_installed,
        "legacy_site": _legacy_site(Path("/etc/nginx/sites-available"), Path("/etc/nginx/sites-enabled")),
        "nginx_running": running,
        "config": cfg,
        "published": (DASHBOARD_WEBROOT / "index.html").is_file(),
        "preview_html": render_dashboard_html(cfg),
    }


def install_dashboard(runner, payload, log):
    log("1/3 Sprawdzanie nginx i portu HTTP…")
    if not runner.which("nginx"):
        if runner.run(["ss", "-H", "-ltn", "sport", "=", ":80"], timeout=10).stdout.strip():
            raise AppError("Port 80 jest zajęty. Sprawdź obecny serwer HTTP przed instalacją nginx.")
        log("2/3 Pobieranie nginx z repozytorium Debiana…")
        runner.run(["apt-get", "update"], timeout=600, log=log)
        runner.run(["apt-get", "install", "-y", "--no-remove", "nginx"], timeout=900, log=log)
    log("3/3 Sprawdzanie składni i publikowanie strony…")
    save_dashboard_config(runner, payload)
    return {"saved": True}


def _check_http(runner, port, expected):
    for attempt in range(6):
        result = runner.run(["curl", "--noproxy", "*", "--max-time", "2", "--max-filesize", "500000",
                             "-fsS", f"http://127.0.0.1:{port}/"], timeout=4, check=False)
        if result.returncode == 0 and result.stdout == expected:
            return
        if attempt < 5:
            time.sleep(0.35)
    raise AppError(f"Nie potwierdzono strony na porcie {port}. Sprawdź inne witryny nginx lub wybierz inny port.")


def save_dashboard_config(
    runner: CommandRunner,
    payload: dict[str, Any],
    *,
    webroot: Path = DASHBOARD_WEBROOT,
    sites_available: Path = Path("/etc/nginx/sites-available"),
    sites_enabled: Path = Path("/etc/nginx/sites-enabled"),
) -> dict[str, Any]:
    """Validate, render static welcome page, write nginx site, test with nginx -t, reload."""
    if payload.get("republish") is True:
        payload = load_config()["dashboard"]
    if payload.get("reset_defaults"):
        dash = default_config()["dashboard"]
    else:
        port = validate_port(payload.get("port", 80), "port strony startowej")
        server_name = require_non_control_str(payload.get("server_name", "Domowy Serwer"), "nazwa serwera", max_len=80)
        title = require_non_control_str(payload.get("title", "Wszystko u siebie."), "tytuł", max_len=120)
        subtitle = require_non_control_str(payload.get("subtitle", ""), "opis", max_len=300, min_len=0)
        logo_text = require_non_control_str(payload.get("logo_text", "S"), "logo", max_len=6)
        theme = str(payload.get("theme", "system"))
        if theme not in ("system", "light", "dark", "gradient"):
            raise ValidationError("Wybierz motyw systemowy, jasny, ciemny lub gradient.")

        raw_buttons = payload.get("buttons")
        if not isinstance(raw_buttons, list) or len(raw_buttons) > 24:
            raise ValidationError("Lista przycisków może zawierać maksymalnie 24 pozycje.")
        clean_buttons: list[dict[str, Any]] = []
        for idx, b in enumerate(raw_buttons, start=1):
            bname = require_non_control_str(b.get("name", ""), "nazwa przycisku", max_len=60)
            bport = validate_port(b.get("local_port", 80), f"port przycisku {bname}")
            remote_url = str(b.get("remote_url") or "").strip()
            if len(remote_url) > 1024:
                raise ValidationError("Adres usługi jest zbyt długi.")
            route = b.get("route", "auto")
            if route not in ("auto", "local", "tailscale", "custom") or (route == "custom" and not remote_url):
                raise ValidationError("Dla własnego adresu wpisz pełny URL aplikacji.")
            parsed_url = urlsplit(remote_url)
            if remote_url and (parsed_url.scheme not in ("https", "http") or not parsed_url.hostname
                               or parsed_url.username or parsed_url.password or parsed_url.query or parsed_url.fragment
                               or any(c.isspace() for c in remote_url) or chr(92) in remote_url):
                raise ValidationError(f"Zdalny adres przycisku „{bname}” musi zaczynać się od https:// lub http://.")
            if parsed_url.port is not None:
                validate_port(parsed_url.port)
            path = validate_url_path(b.get("local_path") or "/")
            if path.startswith("//") or "?" in path or "#" in path:
                raise ValidationError("Podaj samą ścieżkę bez hosta, parametrów i fragmentu.")
            clean_buttons.append(
                {
                    "id": re.sub(r"[^a-zA-Z0-9_-]", "", str(b.get("id") or f"btn-{idx}")) or f"btn-{idx}",
                    "name": bname,
                    "category": require_non_control_str(b.get("category", "USŁUGA"), "kategoria", max_len=40, min_len=0),
                    "description": require_non_control_str(b.get("description", ""), "opis przycisku", max_len=160, min_len=0),
                    "icon": str(b.get("icon") or "globe") if str(b.get("icon") or "globe") in ICONS_SVG else "globe",
                    "local_port": bport,
                    "local_scheme": "https" if b.get("local_scheme") == "https" else "http",
                    "local_path": path,
                    "auto_port": b.get("auto_port") is True,
                    "new_tab": b.get("new_tab") is True,
                    "remote_url": remote_url,
                    "route": route,
                    "visible": bool(b.get("visible", True)),
                    "order": int(b.get("order", idx)),
                }
            )
        dash = {
            "enabled": bool(payload.get("enabled", True)),
            "port": port,
            "server_name": server_name,
            "title": title,
            "subtitle": subtitle,
            "logo_text": logo_text,
            "theme": theme,
            "buttons": clean_buttons,
        }

    with operation_lock("nginx"), operation_lock("storage"):
        avail = sites_available / DASHBOARD_SITE_NAME
        link = sites_enabled / DASHBOARD_SITE_NAME
        if not sites_available.is_dir() or not sites_enabled.is_dir():
            raise AppError("Brak katalogów nginx. Zainstaluj nginx przed publikacją.")
        if (link.is_symlink() and link.resolve() != avail.resolve()) or (link.exists() and not link.is_symlink()):
            raise AppError("Istnieje obca konfiguracja nginx o tej nazwie.")
        if avail.is_symlink() or (avail.exists() and not avail.read_text().startswith("# Managed by server-manager")):
            raise AppError("Nie zastąpiono obcej konfiguracji nginx.")
        original = avail.read_text() if avail.is_file() else None
        enabled = link.is_symlink()
        config = render_dashboard_nginx_conf(dash["port"], webroot)
        legacy = sites_enabled / "lenovo-panel"
        switch_legacy = payload.get("replace_legacy") is True
        if switch_legacy:
            if not dash["enabled"] or dash["port"] != 80 or not _legacy_site(sites_available, sites_enabled):
                raise AppError("Zmieniono poprzednią witrynę lub port. Odśwież ustawienia i sprawdź konfigurację nginx.")
        if not dash["enabled"] and original is None:
            cfg = load_config()
            cfg["dashboard"] = dash
            save_config(cfg)
            return {"saved": True, "config": dash, "preview_html": render_dashboard_html(dash)}
        change = switch_legacy or enabled != dash["enabled"] or (dash["enabled"] and original != config)
        if dash["enabled"] and change:
            listeners = runner.run(["ss", "-H", "-ltnp", "sport", "=", f":{dash['port']}"], timeout=10)
            if any('"nginx"' not in row for row in listeners.stdout.splitlines() if row.strip()):
                raise AppError("Port jest zajęty przez inną usługę. Wybierz inny port nginx.")
            if dash["port"] in (18080, 16233, 9090) or (
                    dash["port"] == load_config()["apps"]["seafile"]["port"]
                    and (sites_enabled / "server-manager-seafile.conf").exists()):
                raise AppError("Port jest przeznaczony dla Cockpita lub proxy aplikacji. Wybierz inny port.")
        if webroot.is_symlink() or any((webroot / f).is_symlink() for f in
                                      ("index.html", "dashboard.css", "dashboard.js", "services.json")):
            raise AppError("Odmowa publikacji przez dowiązanie symboliczne.")
        if dash["enabled"] and original is None and webroot.exists() and any(webroot.iterdir()):
            raise AppError("Katalog strony zawiera istniejące pliki bez zarządzanej konfiguracji nginx.")
        ensure_dir(webroot, mode=0o755)
        assets = {"index.html": render_dashboard_html(dash), "dashboard.css": DASHBOARD_CSS,
                  "dashboard.js": DASHBOARD_JS}
        previous = {name: (webroot / name).read_text() if (webroot / name).is_file() else None for name in assets}
        reloaded = False
        previous_target = legacy.readlink() if switch_legacy else None
        try:
            if switch_legacy:
                backup_file(sites_available / "lenovo-panel", get_backup_dir() / "nginx", prefix="old-")
                legacy.unlink()
            if change:
                backup_file(avail, get_backup_dir() / "nginx", prefix="dash-")
                if dash["enabled"]:
                    atomic_write_text(avail, config, mode=0o644)
                    if not enabled:
                        link.symlink_to(avail)
                elif enabled:
                    link.unlink()
            tested = runner.run(["nginx", "-t"], timeout=15)
            if "conflicting server name" in tested.stderr:
                raise AppError("Wykryto konflikt nazw witryn nginx. Sprawdź konfigurację przed publikacją.")
            for name, text in assets.items():
                atomic_write_text(webroot / name, text, mode=0o644)
            if change or (dash["enabled"] and runner.run(
                    ["systemctl", "is-active", "--quiet", "nginx.service"], check=False).returncode):
                runner.run(["systemctl", "reload-or-restart", "nginx.service"], timeout=30)
                reloaded = True
            if dash["enabled"]:
                _check_http(runner, dash["port"], assets["index.html"])
        except Exception:
            if previous_target and not legacy.is_symlink() and not legacy.exists():
                legacy.symlink_to(previous_target)
            if change:
                if original is None:
                    avail.unlink(missing_ok=True)
                else:
                    atomic_write_text(avail, original, mode=0o644)
                if enabled and not link.is_symlink():
                    link.symlink_to(avail)
                elif not enabled and link.is_symlink():
                    link.unlink()
            for name, content in previous.items():
                if content is None:
                    (webroot / name).unlink(missing_ok=True)
                else:
                    atomic_write_text(webroot / name, content, mode=0o644)
            if reloaded and change:
                runner.run(["nginx", "-t"], timeout=15)
                runner.run(["systemctl", "reload", "nginx.service"], timeout=30)
            raise
        cfg = load_config()
        cfg["dashboard"] = dash
        save_config(cfg)
        guard = verify_mount_guard(runner, check_writable=False, raise_on_error=False)
        if guard["ok"]:
            sync_portable_manifest(cfg)

        sync_registry(runner, webroot)
    return {"saved": True, "config": dash, "preview_html": render_dashboard_html(dash)}
