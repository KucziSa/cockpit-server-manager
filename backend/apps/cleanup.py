"""Remove only known deployment files and unused application images."""
import re
from pathlib import Path

from ..core.config import get_backup_dir, get_plugin_root, portable_dir, sync_portable_manifest
from ..core.errors import AppError, ConflictError, SecurityError
from ..core.files import atomic_write_text, backup_file, parse_dotenv
from ..core.locks import operation_lock
from ..immich.settings import is_legacy_compose
from ..storage.guard import verify_mount_guard

NGINX = Path("/etc/nginx")
APP_IMAGES = {
    "immich": {"ghcr.io/immich-app/immich-server", "ghcr.io/immich-app/immich-machine-learning"},
    "seafile": {"seafileltd/seafile-mc", "onlyoffice/documentserver"},
}


def prepare_cleanup(runner, cfg, app, stack, unit, expected_path, expected_uuid):
    """Do the expensive checks before touching a running installation."""
    guard = verify_mount_guard(runner, app=app, min_free_bytes=0)
    root = Path(guard["mount_point"])
    if str(root/app) != expected_path or not expected_uuid or guard["mount"]["uuid"] != expected_uuid:
        raise ConflictError("Zmieniono dysk lub katalog danych. Sprawdź plan odinstalowania.")
    if not cfg["apps"][app].get("managed") or not cfg["apps"][app].get("installed"):
        raise SecurityError("Usuwanie plików dotyczy tylko zainstalowanych projektów wtyczki.")
    if (stack.parent.is_symlink() or unit.is_symlink() or not unit.is_file()
            or f"WorkingDirectory={stack}\n" not in unit.read_text()
            or f"storage verify-guard --app {app}\n" not in unit.read_text()):
        raise SecurityError("Nie potwierdzono pochodzenia jednostki systemd lub katalogu projektu.")
    files = [stack/"compose.yaml",stack/".env"]
    if app == "immich" and (stack/"compose.hwaccel.yaml").exists():
        files.append(stack/"compose.hwaccel.yaml")
    for path in files:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 131072:
            raise SecurityError("Brak bezpiecznej konfiguracji aplikacji. Sprawdź pliki projektu.")
        if path.name == ".env":
            continue
        raw = path.read_bytes()
        if app == "immich" and path.name == "compose.yaml" and is_legacy_compose(raw):
            continue
        if raw != (get_plugin_root()/"stacks"/app/path.name).read_bytes():
            raise ConflictError("Zmodyfikowano pliki Compose. Zachowano projekt do ręcznego porównania.")
    env = parse_dotenv((stack/".env").read_text())
    expected = ({"DB_DATA_LOCATION":root/app/"postgres","UPLOAD_LOCATION":root/app/"library",
                 "IMMICH_CACHE_LOCATION":root/app/"cache"} if app=="immich" else {"DATA_ROOT":root})
    if any(env.get(k)!=str(path) for k,path in expected.items()):
        raise ConflictError("Pliki projektu wskazują inny dysk. Odinstalowanie zablokowane.")
    secret = portable_dir(root)/"secrets"/(app+".env")
    if secret.exists() and parse_dotenv(secret.read_text()) != env:
        raise ConflictError("Przenośna konfiguracja różni się od lokalnej. Porównaj kopie przed usunięciem aplikacji.")
    for path in [*files,unit]:
        backup_file(path,get_backup_dir()/app,prefix="uninstall-")
    # Keep a usable recovery copy even after deleting the active stack.
    sync_portable_manifest(cfg,mount_point=root)
    if not secret.exists():
        atomic_write_text(secret,(stack/".env").read_text())
    atomic_write_text(portable_dir(root)/"stacks"/(app+"-compose.yaml"),files[0].read_text())
    return files


def application_images(runner, app, stack):
    result = runner.run(["docker","compose","--project-directory",str(stack),"--project-name",app,
                         "-f",str(stack/"compose.yaml"),"config","--images"],cwd=stack,timeout=30)
    repos = APP_IMAGES[app]
    return sorted({ref for ref in result.stdout.splitlines()
                   if ref.partition(":")[0] in repos and re.fullmatch(r"[a-z0-9./-]+:[a-zA-Z0-9_.-]+",ref)})


def remove_images(runner, images, log):
    skipped = []
    for image in images:
        try:
            users = runner.run(["docker","ps","-aq","--filter","ancestor="+image],check=False,timeout=30)
            retained = users.returncode or users.stdout.strip() or runner.run(
                ["docker","image","rm","--no-prune",image],check=False,timeout=180).returncode
        except AppError:
            retained = True
        if retained:
            skipped.append(image)
            log("Pozostawiono obraz współdzielony lub niedostępny: "+image)
        else:
            log("Usunięto obraz "+image)
    return skipped


def remove_seafile_proxy(runner, port, log):
    from ..seafile.manager import render_seafile_nginx_conf
    with operation_lock("nginx"):
        site = NGINX/"sites-available/server-manager-seafile.conf"
        link = NGINX/"sites-enabled"/site.name
        if not site.exists() and not link.is_symlink():
            return
        if (site.is_symlink() or not site.is_file() or site.read_text()!=render_seafile_nginx_conf(listen_port=port)
                or (link.is_symlink() and link.resolve()!=site) or (link.exists() and not link.is_symlink())):
            log("Zachowano niestandardową konfigurację nginx. Sprawdź proxy Seafile.")
            return
        backup_file(site,get_backup_dir()/"nginx",prefix="uninstall-")
        if link.is_symlink():
            link.unlink()
            try:
                runner.run(["nginx","-t"],timeout=20)
                runner.run(["systemctl","reload","nginx.service"],timeout=30)
            except Exception:
                link.symlink_to(site)
                raise
        site.unlink()
