"""Seafile + OnlyOffice stack installation, nginx proxy, seahub JWT config, and diagnostics."""
from __future__ import annotations

import hashlib
import ipaddress
import os
import json
from pathlib import Path
import re
import time
from typing import Any, Callable

from .recovery import REQUIRED, confirmed_versions, inspect_recovery, saved_values
from ..apps.manager import (
    update_images,
    get_app_status,
    install_systemd_unit,
    stack_dir_for,
)
from ..core.config import get_backup_dir, get_plugin_root, load_config, portable_dir, save_config, sync_portable_manifest
from ..core.errors import AppError, ConflictError
from ..core.files import atomic_write_text, backup_file, ensure_dir, generate_secret, parse_dotenv, render_dotenv
from ..core.locks import operation_lock
from ..core.runner import CommandRunner
from ..core.validation import validate_email, validate_hostname, validate_password, validate_port, validate_version_tag
from ..docker.manager import check_project_ownership
from ..storage.guard import verify_mount_guard
from ..storage.manager import ensure_archive_directories, inspect_data_directory

SEAHUB_BLOCK_START = "# >>> server-manager onlyoffice begin >>>"
SEAHUB_BLOCK_END = "# <<< server-manager onlyoffice end <<<"


def load_seafile_versions() -> dict[str, Any]:
    path = get_plugin_root() / "stacks" / "seafile" / "versions.json"
    return json.loads(path.read_text(encoding="utf-8"))


def lan_alias(host: str) -> str:
    """Only add a host-gateway record for a hostname that needs DNS resolution."""
    validated = validate_hostname(host).lower()
    try:
        ipaddress.ip_address(validated)
    except ValueError:
        if validated not in {"localhost", "host.docker.internal", "db", "redis", "seafile", "onlyoffice",
                             "onlyoffice-postgres", "onlyoffice-rabbitmq"}:
            return validated
    return "server-manager-host.internal"


def render_seafile_nginx_conf(
    *,
    listen_port: int = 8080,
    seafile_internal_port: int = 18080,
    onlyoffice_internal_port: int = 16233,
) -> str:
    """
    Generate unified nginx reverse proxy serving Seafile on '/' and OnlyOffice on '/onlyoffice/'.
    Eliminates mixed-content under Tailscale HTTPS Serve (single HTTPS origin).
    """
    return f"""# Managed by server-manager (Seafile + OnlyOffice unified proxy)
map $http_x_forwarded_proto $sm_forwarded_proto {{
    default $http_x_forwarded_proto;
    ""      $scheme;
}}

server {{
    listen {listen_port};
    listen [::]:{listen_port};
    server_name _;
    client_max_body_size 0;
    server_tokens off;

    # Seahub handles save notifications at this exact path, including the prefix.
    location = /onlyoffice/editor-callback/ {{
        proxy_pass http://127.0.0.1:{seafile_internal_port};
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-Host $http_host;
        proxy_set_header X-Forwarded-Proto $sm_forwarded_proto;
        proxy_set_header X-Forwarded-Prefix "";
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
    }}

    # OnlyOffice Document Server under same origin (/onlyoffice/)
    location ^~ /onlyoffice/ {{
        proxy_pass http://127.0.0.1:{onlyoffice_internal_port}/;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-Host $http_host/onlyoffice;
        proxy_set_header X-Forwarded-Proto $sm_forwarded_proto;
        proxy_set_header X-Forwarded-Prefix "";
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        proxy_connect_timeout 60s;
        proxy_buffering off;
    }}

    # Seafile web & seafhttp
    location / {{
        proxy_pass http://127.0.0.1:{seafile_internal_port};
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-Host $http_host;
        proxy_set_header X-Forwarded-Proto $sm_forwarded_proto;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        proxy_connect_timeout 60s;
        proxy_buffering off;
    }}
}}
"""


def build_seahub_onlyoffice_block(
    *,
    onlyoffice_jwt: str,
    csrf_origins: list[str],
    apijs_url: str = "/onlyoffice/web-apps/apps/api/documents/api.js",
    file_server_root: str = "/seafhttp",
) -> str:
    """Build managed Python snippet injected into seahub_settings.py without overwriting custom keys."""
    clean_origins = sorted(set(csrf_origins))
    return "\n".join(
        [
            SEAHUB_BLOCK_START,
            "ENABLE_ONLYOFFICE = True",
            "VERIFY_ONLYOFFICE_CERTIFICATE = True",
            f"ONLYOFFICE_APIJS_URL = {json.dumps(apijs_url)}",
            f"ONLYOFFICE_JWT_SECRET = {json.dumps(onlyoffice_jwt)}",
            "ONLYOFFICE_FILE_EXTENSION = ('doc', 'docx', 'ppt', 'pptx', 'xls', 'xlsx', 'odt', 'fodt', 'odp', 'fodp', 'ods', 'fods')",
            "ONLYOFFICE_EDIT_FILE_EXTENSION = ('docx', 'pptx', 'xlsx')",
            "ONLYOFFICE_FORCE_SAVE = True",
            f"FILE_SERVER_ROOT = {json.dumps(file_server_root)}",
            f"CSRF_TRUSTED_ORIGINS = {json.dumps(clean_origins)}",
            SEAHUB_BLOCK_END,
        ]
    )


def update_seahub_settings(
    seahub_path: Path,
    *,
    onlyoffice_jwt: str,
    csrf_origins: list[str],
    apijs_url: str = "/onlyoffice/web-apps/apps/api/documents/api.js",
) -> Path:
    """Idempotently merge managed OnlyOffice settings into seahub_settings.py."""
    seahub_path.parent.mkdir(parents=True, exist_ok=True)
    existing = seahub_path.read_text(encoding="utf-8") if seahub_path.is_file() else ""
    block = build_seahub_onlyoffice_block(
        onlyoffice_jwt=onlyoffice_jwt,
        csrf_origins=csrf_origins,
        apijs_url=apijs_url,
    )
    pattern = re.compile(re.escape(SEAHUB_BLOCK_START) + r".*?" + re.escape(SEAHUB_BLOCK_END), re.S)
    if pattern.search(existing):
        new_text = pattern.sub(lambda _: block, existing)
    else:
        sep = "\n\n" if existing and not existing.endswith("\n\n") else ""
        new_text = existing + sep + block + "\n"
    owner = seahub_path.stat() if seahub_path.exists() else None
    atomic_write_text(seahub_path, new_text, mode=0o600)
    if owner and os.geteuid() == 0:
        os.chown(seahub_path, owner.st_uid, owner.st_gid, follow_symlinks=False)
    return seahub_path


def _install_nginx_site(
    runner: CommandRunner,
    site_name: str,
    content: str,
    *,
    sites_available: Path = Path("/etc/nginx/sites-available"),
    sites_enabled: Path = Path("/etc/nginx/sites-enabled"),
) -> None:
    with operation_lock("nginx"):
        if not sites_available.is_dir() or not sites_enabled.is_dir():
            raise AppError("Zainstaluj nginx w sekcji Strona startowa.")
        avail = sites_available / site_name
        enabled = sites_enabled / site_name
        linked = enabled.is_symlink()
        if (linked and enabled.resolve() != avail.resolve()) or (not linked and enabled.exists()):
            raise ConflictError("Istnieje inna konfiguracja proxy Seafile. Zachowano oryginał.")
        if avail.is_symlink() or (avail.exists() and not avail.read_text().startswith("# Managed by server-manager")):
            raise ConflictError("Plik proxy Seafile nie należy do panelu.")
        backup = backup_file(avail, get_backup_dir() / "nginx", prefix="site-")
        try:
            atomic_write_text(avail, content, mode=0o644)
            if not linked:
                enabled.symlink_to(avail)
            runner.run(["nginx", "-t"], timeout=15)
            runner.run(["systemctl", "reload-or-restart", "nginx.service"], timeout=30)
        except Exception:
            if not linked and enabled.is_symlink():
                enabled.unlink()
            if backup:
                atomic_write_text(avail, backup.read_text(), mode=0o644)
            else:
                avail.unlink(missing_ok=True)
            raise


def install_seafile(
    runner: CommandRunner,
    *,
    port: int = 8080,
    admin_email: str = "admin@local.lan",
    admin_password: str = "",
    public_host: str = "",
    tailscale_dns: str = "",
    tailscale_https_port: int = 8443,
    autostart: bool = True,
    recovery_mode: bool = False,
    secrets_override: dict[str, str] | None = None,
    recovery_versions: dict[str, str] | None = None,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Install or recover the full Seafile + OnlyOffice stack with unified proxy and JWT."""
    validated_port = validate_port(port, "port Seafile")
    validated_ts_port = validate_port(tailscale_https_port, "port HTTPS Tailscale")
    validated_email = validate_email(admin_email)
    meta = load_seafile_versions()

    with operation_lock("seafile"), operation_lock("storage"):
        if log:
            log("1/8 Weryfikacja dysku danych (Mount Guard)…")
        guard = verify_mount_guard(runner, app="seafile", min_free_bytes=meta["min_free_gb"] * (1024**3))
        mp = Path(guard["mount_point"])
        check_project_ownership(runner, "seafile", installing=True)
        if not runner.which("nginx"):
            raise AppError("Najpierw zainstaluj nginx w sekcji Strona startowa.")
        if validated_port in (16233, 18080, 9090):
            raise ConflictError("Porty 16233, 18080 i 9090 są zarezerwowane dla proxy oraz Cockpita.")
        for candidate in (validated_port, 18080, 16233):
            if runner.run(["ss", "-H", "-ltn", "sport", "=", f":{candidate}"], timeout=10).stdout.strip():
                owned = Path("/etc/nginx/sites-enabled/server-manager-seafile.conf")
                if candidate != validated_port or not owned.is_file() or f"listen {candidate};" not in owned.read_text():
                    raise ConflictError(f"Port {candidate} jest zajęty. Sprawdź aktualne proxy i kontenery.")
        scan = inspect_data_directory(mp)

        if scan["seafile"]["found"] and not recovery_mode:
            raise ConflictError(
                "Wykryto istniejące dane Seafile/OnlyOffice na dysku danych. Użyj trybu odzyskiwania, aby zachować istniejące biblioteki.",
                details={"seafile_scan": scan["seafile"]},
            )

        preserved = {}
        overrides = secrets_override or {}
        if recovery_mode:
            plan = inspect_recovery(mp, scan, meta)
            sf, office = confirmed_versions(plan, recovery_versions)
            meta = dict(meta, default_version=sf, onlyoffice_version=office)
            preserved = saved_values(mp)
            if log:
                log(f"Odzyskiwanie Seafile {meta['default_version']} i OnlyOffice {meta['onlyoffice_version']}.")
            if not isinstance(overrides,dict) or set(overrides)-set(REQUIRED):
                raise ConflictError("Nieznane pola odzyskiwania Seafile.")
            missing = [key for key in plan["missing"] if not overrides.get(key)]
            if missing:
                raise AppError("Wczytaj stary .env albo uzupełnij pola " + ", ".join(missing), code="MISSING_SECRET")
            for key in REQUIRED:
                validate_password(overrides.get(key) or preserved.get(key), key, min_len=1)

        def _pick_secret(key: str, default_len: int = 24) -> str:
            val = overrides.get(key) or preserved.get(key) or ""
            return val or generate_secret(default_len)

        mysql_root = _pick_secret("MYSQL_ROOT_PASSWORD")
        mysql_pass = _pick_secret("MYSQL_PASSWORD")
        seafile_jwt = _pick_secret("SEAFILE_JWT", 32)
        onlyoffice_jwt = _pick_secret("ONLYOFFICE_JWT", 32)
        oo_db_pass = _pick_secret("ONLYOFFICE_DB_PASSWORD")
        if recovery_mode:
            validated_email = validate_email(preserved.get("SEAFILE_ADMIN_EMAIL", validated_email))
            final_admin_pass = preserved.get("SEAFILE_ADMIN_PASSWORD") or generate_secret(24)
        else:
            final_admin_pass = validate_password(admin_password, "hasło administratora Seafile", min_len=12)

        host = validate_hostname(public_host) if public_host else (runner.run(["hostname"], timeout=5, check=False).stdout.strip() or "localhost")
        csrf_origins = [
            f"http://127.0.0.1:{validated_port}",
            f"http://localhost:{validated_port}",
            f"http://{host}:{validated_port}",
            *([f"http://{host}.local:{validated_port}"] if "." not in host else []),
        ]
        if tailscale_dns:
            clean_ts = validate_hostname(tailscale_dns, "adres MagicDNS")
            csrf_origins.append(f"https://{clean_ts}:{validated_ts_port}")
            csrf_origins.append(f"https://{clean_ts}")

        env_entries = {
            "DATA_ROOT": str(mp),
            "TZ": "Europe/Warsaw",
            "SEAFILE_INTERNAL_PORT": "18080",
            "ONLYOFFICE_INTERNAL_PORT": "16233",
            "SEAFILE_SERVER_HOSTNAME": f"{host}:{validated_port}",
            "SEAFILE_LAN_HOST": lan_alias(host),
            "SEAFILE_SERVER_PROTOCOL": "http",
            "SEAFILE_IMAGE": f"{meta['seafile_image_repo']}:{meta['default_version']}",
            "SEAFILE_MARIADB_IMAGE": meta["mariadb_image"],
            "SEAFILE_REDIS_IMAGE": meta["redis_image"],
            "ONLYOFFICE_IMAGE": f"{meta['onlyoffice_image_repo']}:{meta['onlyoffice_version']}",
            "ONLYOFFICE_POSTGRES_IMAGE": meta["onlyoffice_postgres_image"],
            "ONLYOFFICE_RABBITMQ_IMAGE": meta["onlyoffice_rabbitmq_image"],
            "SEAFILE_ADMIN_EMAIL": validated_email,
            "SEAFILE_ADMIN_PASSWORD": final_admin_pass,
            "MYSQL_ROOT_PASSWORD": mysql_root,
            "MYSQL_PASSWORD": mysql_pass,
            "SEAFILE_JWT": seafile_jwt,
            "ONLYOFFICE_JWT": onlyoffice_jwt,
            "ONLYOFFICE_DB_PASSWORD": oo_db_pass,
            "RABBITMQ_PASSWORD": preserved.get("RABBITMQ_PASSWORD") or generate_secret(24),
        }
        env_text = render_dotenv(env_entries, header="Managed by server-manager (Seafile + OnlyOffice)")
        if log:
            log(f"2/8 Przygotowanie struktury katalogów w {mp}/seafile/…")
        ensure_archive_directories(mp, app="seafile")

        sdir = ensure_dir(stack_dir_for("seafile"), mode=0o700)
        src_stack = get_plugin_root() / "stacks" / "seafile"
        compose_dest = sdir / "compose.yaml"
        if recovery_mode:
            for path in (compose_dest, sdir / ".env"):
                if path.is_file() and not path.is_symlink():
                    backup_file(path, get_backup_dir() / "seafile", prefix="pre-recovery-")
        atomic_write_text(compose_dest, (src_stack / "compose.yaml").read_text(encoding="utf-8"), mode=0o600)

        atomic_write_text(sdir / ".env", env_text, mode=0o600)

        compose_cmd = ["docker", "compose", "--project-directory", str(sdir), "--project-name", "seafile", "-f", str(compose_dest)]
        if log:
            log("3/8 Walidacja Docker Compose…")
        runner.run([*compose_cmd, "config", "-q"], cwd=sdir, timeout=30)

        if log:
            log(f"4/8 Pobieranie obrazów Seafile ({meta['default_version']}) i OnlyOffice ({meta['onlyoffice_version']})…")
        runner.run([*compose_cmd, "pull"], cwd=sdir, timeout=2400, log=log)
        verify_mount_guard(runner, app="seafile")
        if recovery_mode:
            backup_file(mp/"seafile/data/seafile/conf/seahub_settings.py", get_backup_dir()/"seafile", prefix="pre-start-")
        if log:
            log("5/8 Konfiguracja reverse proxy nginx (Seafile '/' + OnlyOffice '/onlyoffice/')…")
        _install_nginx_site(
            runner,
            "server-manager-seafile.conf",
            render_seafile_nginx_conf(listen_port=validated_port),
        )

        if log:
            log("6/8 Instalacja dedykowanej jednostki systemd (server-manager-seafile.service)…")
        install_systemd_unit(runner, "seafile", stack_dir=sdir, mount_point=str(mp), compose_files=[compose_dest])
        runner.run(["systemctl", "enable" if autostart else "disable", "server-manager-seafile.service"], timeout=20)

        if log:
            log("7/8 Konfiguracja integracji OnlyOffice JWT w seahub_settings.py i uruchomienie stosu…")
        seahub_path = mp / "seafile" / "data" / "seafile" / "conf" / "seahub_settings.py"
        # Let the image generate its full configuration before merging the managed block.
        runner.run(["systemctl", "start", "server-manager-seafile.service"], timeout=390, log=log)
        verify_mount_guard(runner, app="seafile")
        if not seahub_path.is_file() or seahub_path.is_symlink():
            raise AppError("Seafile nie utworzył pliku seahub_settings.py. Sprawdź dziennik kontenera.")
        backup_file(seahub_path, get_backup_dir() / "seafile", prefix="seahub-")
        update_seahub_settings(seahub_path, onlyoffice_jwt=onlyoffice_jwt, csrf_origins=csrf_origins)
        runner.run([*compose_cmd, "up", "-d", "--no-deps", "--force-recreate", "--pull", "never",
                    "--wait", "--wait-timeout", "240", "seafile"], cwd=sdir, timeout=300, log=log)

        # Save config & portable recovery copies
        cfg = load_config()
        cfg["apps"]["seafile"].update(
            {
                "installed": True,
                "managed": True,
                "port": validated_port,
                "onlyoffice_mode": "subpath",
                "version": meta["default_version"],
                "onlyoffice_version": meta["onlyoffice_version"],
                "compose_dir": str(sdir),
                "tailscale_https_port": validated_ts_port,
                "autostart": bool(autostart),
                "last_updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
        )
        save_config(cfg)
        sync_portable_manifest(cfg, mount_point=mp)
        ensure_dir(portable_dir(mp) / "secrets", mode=0o700)
        ensure_dir(portable_dir(mp) / "stacks", mode=0o700)
        atomic_write_text(portable_dir(mp) / "secrets" / "seafile.env", env_text, mode=0o600)
        atomic_write_text(portable_dir(mp) / "stacks" / "seafile-compose.yaml", compose_dest.read_text(encoding="utf-8"), mode=0o600)

        if log:
            log("8/8 Stos Seafile + OnlyOffice został uruchomiony.")
        return {
            "installed": True,
            "version": meta["default_version"],
            "onlyoffice_version": meta["onlyoffice_version"],
            "port": validated_port,
            "admin_email": validated_email,
            "status": get_app_status(runner, "seafile"),
        }


def update_seafile(
    runner: CommandRunner,
    *,
    seafile_version: str = "",
    onlyoffice_version: str = "",
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Safe update of Seafile + OnlyOffice keeping compatible component versions & autostart."""
    with operation_lock("seafile"), operation_lock("storage"):
        guard = verify_mount_guard(runner, app="seafile", min_free_bytes=4 * (1024**3))
        check_project_ownership(runner, "seafile")
        before = get_app_status(runner, "seafile")
        was_running = before["runtime_state"] in ("running", "starting")
        was_autostart = before["autostart"]

        if before["runtime_state"] not in ("running", "stopped") or before["external"]:
            raise ConflictError("Najpierw sprawdź stan i pochodzenie wszystkich kontenerów aplikacji.")
        sdir = Path(before["compose_dir"])
        env_path = sdir / ".env"
        compose_path = sdir / "compose.yaml"
        if not env_path.is_file() or not compose_path.is_file():
            raise AppError("Brak zarządzanych plików Compose/.env Seafile.", code="NOT_FOUND")

        meta = load_seafile_versions()
        env_data = parse_dotenv(env_path.read_text(encoding="utf-8"))
        backup_file(env_path, get_backup_dir() / "seafile", prefix="pre-update-")

        sf_ver = validate_version_tag(seafile_version) if seafile_version else meta["default_version"]
        oo_ver = validate_version_tag(onlyoffice_version) if onlyoffice_version else meta["onlyoffice_version"]
        for name, repo, target, pinned in (
            ("SEAFILE_IMAGE", meta["seafile_image_repo"], sf_ver, meta["default_version"]),
            ("ONLYOFFICE_IMAGE", meta["onlyoffice_image_repo"], oo_ver, meta["onlyoffice_version"]),
        ):
            image = env_data.get(name, "")
            current = image.removeprefix(repo + ":")
            legacy_oo = name == "ONLYOFFICE_IMAGE" and current == "8.1.0.1"
            if (not image.startswith(repo + ":") or target != pinned
                    or not (legacy_oo or re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", current))
                    or current.split(".")[0] != target.split(".")[0]
                    or tuple(map(int, current.split("."))) > tuple(map(int, target.split(".")))):
                raise ConflictError("Zmiana głównej wersji, cofnięcie lub nieznany obraz wymaga osobnego planu migracji.")
        if log:
            log(f"1/4 Weryfikacja obrazów Seafile {sf_ver} i OnlyOffice {oo_ver}…")
        env_data.setdefault("SEAFILE_LAN_HOST", lan_alias(env_data.get("SEAFILE_SERVER_HOSTNAME", "localhost").split(":")[0]))
        env_data.setdefault("RABBITMQ_PASSWORD", generate_secret(24))
        env_data["SEAFILE_IMAGE"] = f"{meta['seafile_image_repo']}:{sf_ver}"
        env_data["ONLYOFFICE_IMAGE"] = f"{meta['onlyoffice_image_repo']}:{oo_ver}"
        updated_env = render_dotenv(env_data, header="Managed by server-manager (Seafile + OnlyOffice)")

        cmd = ["docker", "compose", "--project-directory", str(sdir), "--project-name", "seafile", "-f", str(compose_path)]
        update_images(runner, cmd, sdir, updated_env, "seafile", was_running, log)
        cfg = load_config()
        cfg["apps"]["seafile"]["version"] = sf_ver
        cfg["apps"]["seafile"]["onlyoffice_version"] = oo_ver
        cfg["apps"]["seafile"]["last_updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        save_config(cfg)
        mp = Path(guard["mount_point"])
        sync_portable_manifest(cfg, mount_point=mp)
        atomic_write_text(portable_dir(mp) / "secrets" / "seafile.env", updated_env, mode=0o600)
        return {
            "updated": True,
            "version": sf_ver,
            "onlyoffice_version": oo_ver,
            "autostart_preserved": was_autostart,
            "status": get_app_status(runner, "seafile"),
        }


def _check_editor_page(runner: CommandRunner, port: int) -> tuple[bool, str]:
    """Probe the real editor entry point without opening a document or following external redirects."""
    base = f"http://127.0.0.1:{port}/onlyoffice/"
    page = "web-apps/apps/documenteditor/main/index.html"
    cmd = ["curl", "-q", "--noproxy", "*", "-sS", "--max-time", "5", "-o", "/dev/null",
           "-w", "%{http_code} %{content_type}\n%{redirect_url}"]
    target = base + page
    for attempt in range(2):
        result = runner.run([*cmd, target], timeout=8, check=False)
        status, _, location = result.stdout.partition("\n")
        if result.returncode:
            return False, "Brak odpowiedzi na żądanie strony edytora."
        if status.split(";")[0].strip().lower() == "200 text/html":
            return True, "Edytor dokumentów zwrócił HTML (HTTP 200)."
        if "/onlyoffice/onlyoffice/" in location:
            return False, "Podwójne /onlyoffice/ w przekierowaniu. Wyczyść X-Forwarded-Prefix w nginx."
        if (attempt or status[:3] not in ("301", "302", "307", "308") or
                not re.fullmatch(re.escape(base) + r"[0-9]+(?:[.-][0-9]+)+/" + re.escape(page), location)):
            return False, "Niepoprawna odpowiedź lub przekierowanie strony edytora."
        target = location


def _check_callback_route(site: Path) -> tuple[bool, str]:
    """Inspect the enabled site. Seahub logs even OPTIONS as an invalid callback."""
    try:
        text = site.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return False, "Nie można odczytać aktywnej witryny nginx wtyczki. Sprawdź własne proxy ręcznie."
    text = re.sub(r"#[^\n]*", "", text)
    match = re.search(r"\blocation\s*=\s*/onlyoffice/editor-callback/\s*\{([^{}]*)\}", text)
    if not match:
        return False, "Brak osobnej reguły dla powiadomień. Seafile może nie otrzymać zmian."
    upstream = re.search(r"\bproxy_pass\s+([^;]+);", match[1])
    if not upstream or upstream[1].strip() != "http://127.0.0.1:18080":
        return False, "Sprawdź port Seafile i usuń końcowy ukośnik w proxy_pass tej reguły."
    return True, "Witryna nginx przekazuje pełną ścieżkę do Seafile. Test nie zapisuje dokumentu."


def diagnose_onlyoffice_integration(
    runner: CommandRunner, *, site: Path = Path("/etc/nginx/sites-enabled/server-manager-seafile.conf"),
) -> dict[str, Any]:
    """Check editor, proxy, container connectivity and settings without exposing secrets."""
    cfg = load_config()
    sf_cfg = cfg["apps"]["seafile"]
    mp = Path(cfg["storage"]["mount_point"])
    port = int(sf_cfg.get("port", 8080))
    sdir = Path(sf_cfg.get("compose_dir") or stack_dir_for("seafile"))
    checks: list[dict[str, Any]] = []

    def add_check(check_id: str, label: str, ok: bool, detail: str, remediation: str = "") -> None:
        checks.append({"id": check_id, "label": label, "ok": ok, "detail": detail, "remediation": remediation})

    # 1. Seafile ping via nginx proxy
    sf_ping = runner.run(["curl", "-fsS", "--max-time", "5", f"http://127.0.0.1:{port}/api2/ping/"], timeout=10, check=False)
    add_check(
        "seafile_http",
        "Dostępność Seafile (nginx)",
        sf_ping.returncode == 0 and "pong" in sf_ping.stdout.lower(),
        sf_ping.stdout.strip() or sf_ping.stderr.strip() or f"kod {sf_ping.returncode}",
        "Sprawdź, czy kontener seafile i proxy nginx na porcie 8080 działają.",
    )

    # 2. OnlyOffice healthcheck via nginx /onlyoffice/healthcheck
    oo_ping = runner.run(
        ["curl", "-fsS", "--max-time", "5", f"http://127.0.0.1:{port}/onlyoffice/healthcheck"],
        timeout=10,
        check=False,
    )
    add_check(
        "onlyoffice_http",
        "Dostępność OnlyOffice (/onlyoffice/healthcheck)",
        oo_ping.returncode == 0 and "true" in oo_ping.stdout.lower(),
        oo_ping.stdout.strip() or oo_ping.stderr.strip() or f"kod {oo_ping.returncode}",
        "Sprawdź kontener seafile-onlyoffice oraz blok location /onlyoffice/ w nginx.",
    )

    # 3. OnlyOffice editor api.js asset availability
    apijs = runner.run(
        ["curl", "-fsSI", "--max-time", "5", f"http://127.0.0.1:{port}/onlyoffice/web-apps/apps/api/documents/api.js"],
        timeout=10,
        check=False,
    )
    add_check(
        "onlyoffice_apijs",
        "Zasób edytora OnlyOffice (api.js)",
        apijs.returncode == 0 and "200" in apijs.stdout,
        (apijs.stdout.splitlines()[0] if apijs.stdout else apijs.stderr.strip()) or "brak odpowiedzi",
        "Zweryfikuj ONLYOFFICE_APIJS_URL oraz reguły reverse proxy.",
    )

    editor_ok, detail = _check_editor_page(runner, port)
    add_check("onlyoffice_editor", "Strona edytora dokumentów OnlyOffice", editor_ok, detail,
              "Porównaj konfigurację nginx z szablonem wtyczki. Ścieżka /onlyoffice/ powinna wystąpić raz.")

    callback_ok, detail = _check_callback_route(site)
    add_check(
        "onlyoffice_callback", "Trasa powiadomień o zapisie do Seafile", callback_ok, detail,
        "Porównaj location = /onlyoffice/editor-callback/ z szablonem wtyczki i przeładuj nginx po nginx -t.",
    )

    # 4. Container-to-container DNS & reachability
    oo_to_sf = runner.run(
        ["docker", "exec", "seafile-onlyoffice", "curl", "-fsS", "--max-time", "5", "http://seafile:80/api2/ping/"],
        timeout=12,
        check=False,
    )
    add_check(
        "intercontainer_callback",
        "Komunikacja kontenerów OnlyOffice → Seafile (DNS i HTTP)",
        oo_to_sf.returncode == 0 and "pong" in oo_to_sf.stdout.lower(),
        "Połączenie wewnętrzne seafile-net działa" if oo_to_sf.returncode == 0 else (oo_to_sf.stderr.strip() or "brak połączenia"),
        "Upewnij się, że oba kontenery należą do wspólnej sieci seafile-net.",
    )

    # 5. JWT consistency check WITHOUT disclosing secret value (compare SHA-256 prefix only)
    env_jwt = ""
    if (sdir / ".env").is_file():
        env_jwt = parse_dotenv((sdir / ".env").read_text(encoding="utf-8")).get("ONLYOFFICE_JWT", "")
    seahub_path = mp / "seafile" / "data" / "seafile" / "conf" / "seahub_settings.py"
    seahub_jwt = ""
    seahub_text = ""
    if seahub_path.is_file():
        seahub_text = seahub_path.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"ONLYOFFICE_JWT_SECRET\s*=\s*['\"]([^'\"]+)['\"]", seahub_text)
        if m:
            seahub_jwt = m.group(1)
    jwt_match = bool(env_jwt) and bool(seahub_jwt) and (env_jwt == seahub_jwt)
    jwt_fp = hashlib.sha256(env_jwt.encode()).hexdigest()[:8] if env_jwt else "brak"
    add_check(
        "jwt_consistency",
        "Zgodność sekretu JWT (bez ujawniania klucza)",
        jwt_match,
        f"Zgodny (skrót SHA256: {jwt_fp}…)" if jwt_match else "Niezgodność lub brak klucza JWT w .env / seahub_settings.py",
        "Zsynchronizuj ONLYOFFICE_JWT_SECRET w seahub_settings.py z ONLYOFFICE_JWT w .env i zrestartuj Seafile.",
    )

    # 6. HTTPS / Tailscale Serve & mixed-content check
    ts_serve = runner.run(["tailscale", "serve", "status", "--json"], timeout=10, check=False) if runner.which("tailscale") else None
    has_https_serve = False
    if ts_serve and ts_serve.returncode == 0 and ts_serve.stdout.strip():
        try:
            serve_data = json.loads(ts_serve.stdout)
            has_https_serve = bool(serve_data.get("Web"))
        except json.JSONDecodeError:
            has_https_serve = False
    relative_apijs = "/onlyoffice/" in seahub_text
    add_check(
        "https_tailscale",
        "Gotowość HTTPS / Tailscale Serve (brak mixed-content)",
        relative_apijs,
        (
            "Użyto wspólnego originu /onlyoffice/ — brak mixed-content"
            + (" (Tailscale Serve aktywne)" if has_https_serve else " (Tailscale Serve jeszcze nieskonfigurowane)")
            if relative_apijs
            else "ONLYOFFICE_APIJS_URL nie korzysta z relatywnej ścieżki /onlyoffice/ — ryzyko mixed-content pod HTTPS."
        ),
        "Skonfiguruj Tailscale Serve HTTPS → 127.0.0.1:8080 i użyj /onlyoffice/ jako ścieżki APIJS.",
    )

    # 7. CSRF_TRUSTED_ORIGINS presence
    has_csrf = "CSRF_TRUSTED_ORIGINS" in seahub_text
    add_check(
        "csrf_origins",
        "Konfiguracja CSRF_TRUSTED_ORIGINS",
        has_csrf,
        "Obecna w seahub_settings.py" if has_csrf else "Brak wpisu CSRF_TRUSTED_ORIGINS",
        "Dodaj adresy LAN i MagicDNS do CSRF_TRUSTED_ORIGINS.",
    )

    all_ok = all(c["ok"] for c in checks)
    return {"ok": all_ok, "checks": checks}
