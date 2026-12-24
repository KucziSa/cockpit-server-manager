"""Update recognised pre-Server Manager Compose stacks without adopting their databases."""
from __future__ import annotations

from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from ..core.config import get_backup_dir, get_state_dir
from ..core.errors import AppError, ConflictError
from ..core.files import atomic_write_text, ensure_dir
from ..core.locks import operation_lock
from ..docker.manager import list_containers
from ..storage.guard import verify_mount_guard

# Only the audited layouts can be executed. Never trust a path or a command from the UI.
LAYOUTS = {
    "immich": {"36394552aa54dae84d1d43d76d29baa0bad44f98041501becd781942073faebc"},
    "seafile": {"cca5d4b12a29903354a78cac0a14daf98b774c80c621d3dd736516e5e302cdf4",
                "1195a8a1144778a9497ea50a3a4e12e2ff2a9ea73cf7a0ac0b1fbba42c25fa9d"},
}
TARGETS = {
    "immich": {"immich-server": "ghcr.io/immich-app/immich-server:v3",
               "immich-machine-learning": "ghcr.io/immich-app/immich-machine-learning:v3"},
    "seafile": {"seafile": "seafileltd/seafile-mc:13.0-latest",
                "onlyoffice": "onlyoffice/documentserver:8.1.0.1"},
}
DEPENDENCIES = {"immich": {"database", "redis"},
                "seafile": {"db", "redis", "onlyoffice-postgres", "onlyoffice-rabbitmq"}}
DATA = {"immich": {"library", "postgres"},
        "seafile": {"mysql", "data", "onlyoffice/data", "onlyoffice/logs", "onlyoffice/lib",
                    "onlyoffice/postgres"}}


def _source(app, items):
    if not items or any(c.get("managed") or c.get("compose_project") != app for c in items):
        raise ConflictError("Nie rozpoznano jednego projektu Compose.")
    services = {c.get("compose_service"): c for c in items}
    if set(services) != set(TARGETS[app]) | DEPENDENCIES[app] or len(services) != len(items):
        raise ConflictError("Lista usług nie zgadza się z projektem. Sprawdź kontenery.")
    paths = {c.get("compose_working_dir", "") for c in items}
    if len(paths) != 1:
        raise ConflictError("Kontenery pochodzą z różnych katalogów.")
    path = Path(paths.pop())
    if (not re.fullmatch(r"/home/[a-zA-Z0-9._-]+/(Pulpit|Desktop)/" + app, str(path))
            or path.resolve() != path):
        raise ConflictError("Nieznany katalog projektu Compose.")
    for name in ("docker-compose.yml", ".env"):
        file = path / name
        if not file.is_file() or file.is_symlink() or file.stat().st_size > 131072:
            raise ConflictError("Sprawdź pliki docker-compose.yml i .env w katalogu aplikacji.")
    if any((path / name).exists() for name in ("docker-compose.override.yml", "docker-compose.override.yaml",
                                                "compose.yml", "compose.yaml", "compose.override.yml", "compose.override.yaml")):
        raise ConflictError("Wykryto dodatkowy plik Compose. Sprawdź projekt przed zmianą.")
    raw = (path / "docker-compose.yml").read_bytes()
    if hashlib.sha256(raw).hexdigest() not in LAYOUTS[app]:
        raise ConflictError("Zmieniono szablon Compose. Automatyczna aktualizacja jest zablokowana.")
    for key, image in TARGETS[app].items():
        if services[key].get("image") != image:
            raise ConflictError("Wykryto inny kanał obrazu. Nie zmieniono wersji aplikacji.")
    if len({c["running"] for c in items}) != 1:
        raise ConflictError("Część kontenerów jest zatrzymana. Sprawdź projekt przed aktualizacją.")
    return path, raw, services


def availability(app, items):
    try:
        path, _, _ = _source(app, items)
        return {"supported": True, "channel": "v3" if app == "immich" else "13.0-latest · OnlyOffice 8.1.0.1",
                "directory": str(path), "running": items[0]["running"]}
    except (OSError, RuntimeError, AppError) as exc:
        return {"supported": False, "reason": str(exc) if isinstance(exc, AppError) else "Nie można odczytać projektu."}


def _verify_files(app, items):
    path, raw, services = _source(app, items)
    with os.fdopen(os.open(path / ".env", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ConflictError("Plik .env ma niewłaściwy typ.")
        env = f.read(131073)
    if len(env) > 131072 or re.search(rb"(?im)^\s*(?:export\s+)?(?:COMPOSE_|DOCKER_)", env):
        raise ConflictError("Sprawdź rozmiar i ustawienia środowiska Compose.")
    return path, raw, env, services


def _validate_config(app, config, services, mount):
    if config.get("name") != app or set(config.get("services", {})) != set(services):
        raise ConflictError("Plik Compose nie odpowiada uruchomionemu projektowi.")
    expected = {str(mount / app / p) for p in DATA[app]}
    found = set()
    for key, spec in config["services"].items():
        current = services[key]
        if spec.get("container_name") != current["name"] or spec.get("restart", "no") != current["restart_policy"]:
            raise ConflictError("Zmieniono nazwy kontenerów lub autostart. Sprawdź konfigurację.")
        if key in TARGETS[app] and spec.get("image") != TARGETS[app][key]:
            raise ConflictError("Tag obrazu jest inny niż w działającej instalacji.")
        binds = {(v["source"], v["target"]) for v in spec.get("volumes", []) if v["type"] == "bind"}
        live = {(v["source"], v["destination"]) for v in current["volumes"] if v["type"] == "bind"}
        if binds != live:
            raise ConflictError("Katalogi danych w Compose i Dockerze są różne.")
        found.update(src for src, _ in binds if src != "/etc/localtime")
    if found != expected or any(not Path(p).is_dir() or Path(p).resolve() != Path(p)
                                or Path(p).stat().st_dev != mount.stat().st_dev for p in expected):
        raise ConflictError("Nie potwierdzono wszystkich katalogów danych na zatwierdzonym dysku.")


def update_existing(runner, app, *, log=None, preview=False):
    """Use a private snapshot. Only the approved services are pulled and recreated."""
    notify = log or (lambda line: None)
    with operation_lock(app), operation_lock("storage"), operation_lock("docker"):
        notify("1/4 Sprawdzanie UUID, projektu i wolnego miejsca…")
        guard = verify_mount_guard(runner, app=app, min_free_bytes=3 * 1024**3, check_writable=not preview)
        mount = Path(guard["mount_point"])
        def snapshot():
            items = list_containers(runner, include_stats=False)["groups"][app]
            return _verify_files(app, items)
        path, raw, env, services = snapshot()
        running = next(iter(services.values()))["running"]
        targets = list(TARGETS[app])
        # Docker records the path of -f in its labels. Keep the approved file accessible
        # after recreation, and discard only read-only verification workspaces.
        workspace = (tempfile.TemporaryDirectory(dir=ensure_dir(get_state_dir())) if preview else
                     nullcontext(tempfile.mkdtemp(prefix=app+"-", dir=ensure_dir(get_backup_dir() / "compose"))))
        with workspace as temp:
            folder = Path(temp)
            yaml = folder / "snapshot.yml"
            env_path = folder / ".env"
            atomic_write_text(env_path, env.decode(), mode=0o600)
            # Point Immich's two env_file entries at the same immutable snapshot.
            body = raw.decode().replace("      - .env\n", f"      - {env_path}\n")
            atomic_write_text(yaml, body, mode=0o600)
            cmd = ["docker", "compose", "--project-directory", str(path), "-p", app,
                   "--env-file", str(env_path), "-f", str(yaml)]
            try:
                result = runner.run([*cmd, "config", "--format", "json"], timeout=30, check=False)
                if result.returncode:
                    raise ValueError()
                config = json.loads(result.stdout)
            except (ValueError, AppError):
                raise ConflictError("Nie udało się sprawdzić konfiguracji Compose. Zweryfikuj plik .env.") from None
            _validate_config(app, config, services, mount)
            up = ["up", "-d", "--no-deps", "--no-build", "--pull", "never", "--wait",
                  "--wait-timeout", "240", *targets]
            if preview:
                return {"verified": True, "services": targets, "running": running}
            atomic_write_text(folder / "docker-compose.yml", raw.decode(), mode=0o600)
            notify(f"Kopia konfiguracji w {folder}.")
            notify("2/4 Pobieranie obrazów dla usług " + ", ".join(targets))
            runner.run([*cmd, "pull", *targets], timeout=2400, log=log)
            notify("3/4 Ponowna kontrola dysku, kontenerów i plików…")
            verify_mount_guard(runner, app=app, min_free_bytes=3 * 1024**3)
            other_path, other_raw, other_env, other = snapshot()
            if ((other_path, other_raw, other_env) != (path, raw, env)
                    or any((c["id"], c["running"]) != (other[k]["id"], other[k]["running"])
                           for k, c in services.items())):
                raise ConflictError("Projekt zmienił się podczas pobierania. Pominięto uruchomienie.")
            _validate_config(app, config, other, mount)
            if running:
                notify("4/4 Włączanie pobranych obrazów i sprawdzanie gotowości…")
                runner.run([*cmd, *up], timeout=360, log=log)
            else:
                notify("4/4 Pobrano obrazy. Aplikacja pozostaje wyłączona.")
            return {"updated": True, "running": running, "services": targets}
