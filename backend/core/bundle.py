"""Create a fresh, private desktop bundle as its owner; never install services here."""
import os
from pathlib import Path
import pwd
import re

from .config import get_plugin_root, default_config
from .locations import default_locations
from .files import generate_secret, parse_dotenv, render_dotenv
from .validation import validate_abs_path, validate_email, validate_password, validate_port, validate_hostname
from ..nginx.manager import render_dashboard_nginx_conf, render_dashboard_html, DASHBOARD_JS, DASHBOARD_CSS
from ..seafile.manager import build_seahub_onlyoffice_block, render_seafile_nginx_conf, lan_alias

ALLOWED = {
    'immich/compose.yaml', 'immich/.env', 'seafile/compose.yaml', 'seafile/.env',
    'seafile/seahub_settings.fragment.py', 'samba/share.conf', 'tailscale/README.txt',
    'nginx/index.html', 'nginx/dashboard.js', 'nginx/dashboard.css', 'nginx/services.json',
    'nginx/server-manager-dashboard.conf', 'nginx/server-manager-seafile.conf',
}


def generate(data):
    root = get_plugin_root()
    mp = validate_abs_path(data.get("mount"), "katalog danych")
    if str(mp).startswith("//") or not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(mp)):
        raise ValueError("Nieprawidłowa ścieżka katalogu danych.")
    port = validate_port(data.get("port"))
    immich_port = validate_port(data.get("immich_port"))
    if len({port, immich_port, 80, 9090, 18080, 16233}) != 6:
        raise ValueError("Porty aplikacji kolidują ze sobą lub z usługami panelu.")
    paths = default_locations(mp)
    host = validate_hostname(data.get("public_host") or "nas.local")
    files = {}
    for app in ("immich", "seafile"):
        stack = root / "stacks" / app
        files[app + "/compose.yaml"] = (stack / "compose.yaml").read_text()
        env = parse_dotenv((stack / "env.example").read_text())
        for key in env:
            if env[key] == "CHANGE_ME_GENERATED_AUTOMATICALLY":
                env[key] = generate_secret(32)
        if app == "immich":
            env.update(IMMICH_CACHE_LOCATION=paths["immich_cache"], UPLOAD_LOCATION=paths["immich_library"], DB_DATA_LOCATION=paths["immich_postgres"],
                       IMMICH_PORT=str(immich_port))
        else:
            env.update(DATA_ROOT=str(mp), SEAFILE_ADMIN_EMAIL=validate_email(data.get("email")),
                       SEAFILE_ADMIN_PASSWORD=validate_password(data.get("password"), min_len=12),
                       SEAFILE_LAN_HOST=lan_alias(host), SEAFILE_SERVER_HOSTNAME=f"{host}:{port}")
            files["seafile/seahub_settings.fragment.py"] = build_seahub_onlyoffice_block(
                onlyoffice_jwt=env["ONLYOFFICE_JWT"], csrf_origins=[f"http://{host}:{port}", f"http://localhost:{port}"])
        files[app + "/.env"] = render_dotenv(env)
    dashboard = default_config()["dashboard"]
    for btn in dashboard["buttons"]:
        if btn["id"] in ("seafile", "immich"):
            btn["local_port"] = port if btn["id"] == "seafile" else immich_port
    files["nginx/index.html"] = render_dashboard_html(dashboard)
    files["nginx/dashboard.js"] = DASHBOARD_JS
    files["nginx/dashboard.css"] = DASHBOARD_CSS
    files["nginx/services.json"] = "{}\n"
    files["nginx/server-manager-seafile.conf"] = render_seafile_nginx_conf(listen_port=port)
    files["nginx/server-manager-dashboard.conf"] = render_dashboard_nginx_conf()
    files["samba/share.conf"] = (root / "templates/samba/share.conf.example").read_text()
    files["tailscale/README.txt"] = ("W panelu Tailscale zainstaluj pakiet i zaloguj urządzenie. "
        f"Skonfiguruj HTTPS Serve do portu {port} dla Seafile i {immich_port} dla Immich. "
        "Sprawdź połączenie z drugiego urządzenia w tailnecie.")
    validate_files(files)
    return {"files": files}


def desktop_for(account):
    home = Path(account.pw_dir)
    config = home / '.config/user-dirs.dirs'
    desktop = home / ('Pulpit' if (home / 'Pulpit').is_dir() else 'Desktop' if (home / 'Desktop').is_dir() else 'Pulpit')
    if config.is_file():
        match = re.search(r'^XDG_DESKTOP_DIR="([^"\n]+)"$', config.read_text(), re.M)
        if match:
            value = match[1].replace('${HOME}', str(home)).replace('$HOME', str(home))
            if '$' not in value and '`' not in value:
                desktop = Path(value)
    if not desktop.is_absolute() or desktop.resolve() == home.resolve() or not desktop.resolve().is_relative_to(home.resolve()):
        raise RuntimeError('Pulpit musi być katalogiem wewnątrz katalogu domowego użytkownika.')
    return desktop


def validate_files(files):
    if not isinstance(files, dict) or set(files) != ALLOWED:
        raise RuntimeError('Niekompletny albo nieprawidłowy zestaw plików instalacji.')
    if any(not isinstance(text, str) or '\0' in text or len(text.encode()) > 100000 for text in files.values()):
        raise RuntimeError('Nieprawidłowa zawartość pliku instalacji.')


def create_files(desktop, files):
    validate_files(files)
    directories = sorted({name.split('/')[0] for name in files})
    collisions = [str(desktop / name) for name in directories if os.path.lexists(desktop / name)]
    if collisions:
        raise RuntimeError('Nie nadpisano istniejących katalogów: ' + ', '.join(collisions) + '. Pobierz pliki lub użyj nowej maszyny.')
    created_dirs, created_files = [], []
    try:
        desktop.mkdir(parents=True, exist_ok=True)
        for directory in directories:
            target = desktop / directory
            target.mkdir(mode=0o700)
            created_dirs.append(target)
        for name, text in files.items():
            target = desktop / name
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            created_files.append((target, os.fstat(fd).st_ino))
            with os.fdopen(fd, 'w') as stream:
                stream.write(text)
    except Exception:
        for path, inode in reversed(created_files):
            if path.exists() and path.lstat().st_ino == inode:
                path.unlink()
        for path in reversed(created_dirs):
            try:
                path.rmdir()
            except OSError:
                pass  # Never remove files someone else has added.
        raise
    return {'message': 'Utworzono prywatne katalogi i pliki. Żadna usługa nie została zainstalowana ani uruchomiona.',
            'desktop': str(desktop), 'files': sorted(files)}


def prepare(data):
    username = data.get('user', '')
    if not re.fullmatch(r'[a-z_][a-z0-9_-]{0,31}', username):
        raise RuntimeError('Nieprawidłowy użytkownik Linux.')
    account = pwd.getpwnam(username)
    if account.pw_uid < 1000 or account.pw_uid == 65534:
        raise RuntimeError('Wybierz zwykłego użytkownika Linux, nie konto systemowe.')
    if os.geteuid() == 0:
        os.initgroups(username, account.pw_gid)
        os.setgid(account.pw_gid)
        os.setuid(account.pw_uid)
    elif os.geteuid() != account.pw_uid:
        raise RuntimeError('Brak uprawnień do katalogu użytkownika.')
    os.umask(0o077)
    desktop = desktop_for(account)
    if data.get('operation') == 'info':
        return {'desktop': str(desktop), 'user': username,
                'existing': [name for name in ('immich', 'seafile', 'samba', 'nginx', 'tailscale') if os.path.lexists(desktop / name)]}
    if data.get('operation') != 'write':
        raise RuntimeError('Nieznana operacja konfiguratora.')
    validate_files(data.get('files'))
    if str(desktop) != data.get("desktop"):
        raise ValueError("Ścieżka pulpitu zmieniła się. Sprawdź ją ponownie.")
    return create_files(desktop, data['files'])
