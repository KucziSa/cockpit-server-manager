"""Explicit, separately confirmed migrations. Never run from a routine update."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import time

from ..apps.existing import _verify_files, update_existing
from ..apps.manager import get_app_status, install_systemd_unit, stack_dir_for
from ..core.config import get_backup_dir, get_plugin_root, load_config, portable_dir, save_config, sync_portable_manifest
from ..core.errors import AppError, ConflictError, SecurityError
from ..core.files import atomic_write_json, atomic_write_text, ensure_dir, parse_dotenv, render_dotenv
from ..core.locks import operation_lock
from ..core.validation import validate_port
from ..docker.manager import check_project_ownership
from ..storage.guard import verify_mount_guard
from ..storage.manager import inspect_data_directory
from .manager import load_immich_versions
from .settings import check_cluster, credentials, is_legacy_compose, recovered_version, tag, verify_connection

UNIT = "server-manager-immich.service"
SERVICES = {"immich-server":"immich_server", "immich-machine-learning":"immich_machine_learning",
            "redis":"immich_redis", "database":"immich_postgres"}
GIB = 1024**3
DRI = Path("/dev/dri")


def source(app):
    if app["external"]:
        _, raw, env, _ = _verify_files("immich", app["containers"])
        return {".env":env.decode(), "docker-compose.yml":raw.decode()}
    root = stack_dir_for("immich")
    if Path(app["compose_dir"]) != root or root.is_symlink():
        raise ConflictError("Sprawdź położenie zarządzanego projektu Immich.")
    files = {}
    for name in (".env","compose.yaml","compose.hwaccel.yaml"):
        path = root/name
        if name == "compose.hwaccel.yaml" and not path.exists():
            continue
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 131072:
            raise ConflictError("Nie można potwierdzić plików konfiguracji.")
        files[name] = path.read_text()
    return files


def check_live_database(runner, env):
    try:
        result = runner.run(["docker","inspect","--format","{{json .Config.Env}}","immich_postgres"],
                            check=False, timeout=15, extra_secrets=[env["DB_PASSWORD"]])
        actual = dict(item.split("=", 1) for item in json.loads(result.stdout))
        if not result.returncode and all(actual.get(key) == env[field] for key, field in (
                ("POSTGRES_PASSWORD","DB_PASSWORD"), ("POSTGRES_USER","DB_USERNAME"),
                ("POSTGRES_DB","DB_DATABASE_NAME"))):
            return
    except (AppError, ValueError, TypeError, AttributeError):
        pass
    raise ConflictError("Nie potwierdzono zgodności danych logowania PostgreSQL z kontenerem.")


def verified_source(runner, action):
    guard = verify_mount_guard(runner, app="immich", min_free_bytes=5*GIB, check_writable=False)
    mp = Path(guard["mount_point"])
    app = get_app_status(runner, "immich")
    if app["runtime_state"] != "running" or app["health"] != "healthy":
        raise ConflictError("Uruchom Immich i poczekaj na gotowość kontenerów.")
    services = {c["compose_service"]: c for c in app["containers"]}
    if len(app["containers"]) != 4 or set(services) != set(SERVICES):
        raise ConflictError("Wymagany jest pełny zestaw czterech usług Immich.")
    for key, name in SERVICES.items():
        c = services[key]
        if c["name"] != name or c["compose_project"] != "immich" or not c["running"]:
            raise ConflictError("Niezgodne nazwy lub stan kontenerów Immich.")
    files = source(app)
    env = parse_dotenv(files[".env"])
    if app["external"]:
        if action != "migrate-v4":
            raise ConflictError("Najpierw przenieś rozpoznaną instalację do v4.")
        if not DRI.is_dir():
            raise ConflictError("Brak urządzenia graficznego używanego przez wcześniejszy projekt.")
        update_existing(runner, "immich", preview=True)
        if set(env) - {"UPLOAD_LOCATION","DB_DATA_LOCATION","TZ","IMMICH_VERSION","DB_PASSWORD",
                       "DB_USERNAME","DB_DATABASE_NAME"}:
            raise ConflictError("Niestandardowe zmienne starego projektu wymagają ręcznego porównania.")
        if any(c["restart_policy"] != "always" for c in app["containers"]):
            raise ConflictError("Nie potwierdzono zasad autostartu starszego projektu.")
        if any((stack_dir_for("immich") / name).exists() for name in (".env","compose.yaml","compose.hwaccel.yaml")):
            raise ConflictError("Istnieje już druga konfiguracja zarządzana. Porównaj ją przed migracją.")
    else:
        check_project_ownership(runner, "immich")
        for name, body in files.items():
            if name == "compose.yaml" and is_legacy_compose(body.encode()):
                continue
            if name != ".env" and body != (get_plugin_root()/"stacks/immich"/name).read_text():
                raise ConflictError("Zmieniono szablon Immich. Porównaj go z paczką przed migracją.")
        if not app["unit_loaded"]:
            raise ConflictError("Brak usługi systemowej Immich.")
    scan = inspect_data_directory(mp)["immich"]
    if not scan["library_present"] or scan["legacy_upload_dir"] or scan["postgres_version"] != "14":
        raise ConflictError("Sprawdź bibliotekę i wersję PostgreSQL. Ta ścieżka dotyczy PostgreSQL 14.")
    check_cluster(mp, "14")
    pinned = recovered_version(env.get("IMMICH_VERSION",""),app["version"])
    if action == "migrate-pg19" and "." not in pinned:
        raise ConflictError("Przed zmianą PostgreSQL potwierdź dokładną wersję Immich v4.")
    needs = "v3" if action=="migrate-v4" else "v4"
    if any(tag(version).split(".")[0] != needs for version in (env.get("IMMICH_VERSION"),app["version"])):
        raise ConflictError("Wersje w projekcie i w uruchomionym kontenerze muszą odpowiadać "+needs+".")
    meta = load_immich_versions()
    if not app["external"] and (env.get("IMMICH_POSTGRES_IMAGE") != meta["legacy_postgres_image"]
            or env.get("IMMICH_REDIS_IMAGE") != meta["redis_image"]
            or env.get("IMMICH_CACHE_LOCATION") != str(mp/"immich/cache")
            or set(env) - {"UPLOAD_LOCATION","DB_DATA_LOCATION","TZ","IMMICH_VERSION","DB_PASSWORD",
                           "DB_USERNAME","DB_DATABASE_NAME","IMMICH_REDIS_IMAGE","IMMICH_CACHE_LOCATION",
                           "IMMICH_POSTGRES_IMAGE","IMMICH_PORT"}):
        raise ConflictError("Niestandardowe ustawienia projektu wymagają ręcznego porównania.")
    if services["database"]["image"] != meta["legacy_postgres_image"]:
        raise ConflictError("Nie rozpoznano źródłowego obrazu PostgreSQL 14 z VectorChord.")
    for key, service, folder, dest in (("DB_DATA_LOCATION","database","postgres","/var/lib/postgresql/data"),
                                       ("UPLOAD_LOCATION","immich-server","library","/data")):
        path = str(mp / "immich" / folder)
        binds = {m["destination"]:m["source"] for m in services[service]["volumes"] if m["type"]=="bind"}
        if env.get(key) != path or binds.get(dest) != path:
            raise ConflictError("Ścieżki projektu i aktywnych kontenerów nie zgadzają się z dyskiem.")
        if any(m["destination"].startswith(dest+"/") for m in services[service]["volumes"]):
            raise ConflictError("Dodatkowe podmontowania wymagają osobnego planu.")
    credentials(env.get("DB_PASSWORD"),env.get("DB_USERNAME",""),env.get("DB_DATABASE_NAME",""),True)
    check_live_database(runner, env)
    verify_connection(runner, "14")
    db = mp/"immich/postgres"
    size = int(runner.run(["du","-sk",str(db)],timeout=180).stdout.split()[0])*1024
    dest = get_backup_dir().resolve()
    parent = next(p for p in (dest,*dest.parents) if p.is_dir())
    if dest.is_relative_to(mp.resolve()) or shutil.disk_usage(parent).free < size + GIB:
        raise ConflictError("Sprawdź miejsce na konfigurację i zrzut bazy poza katalogiem danych.")
    if guard.get("mode") == "system":
        needed = (3 if action=="migrate-pg19" else 1)*size + 5*GIB
        if guard["free_bytes"] < needed:
            raise ConflictError("Zostaw miejsce na kopię, bazę oraz 5 GiB zapasu dla Debiana.")
    if action=="migrate-pg19":
        if any((db/n).exists() or (db/n).is_symlink() for n in ("19","19.tmp","14.bak")):
            raise ConflictError("Znaleziono ślady wcześniejszej migracji PostgreSQL. Sprawdź kopię.")
        if guard["free_bytes"] < 2*size + GIB:
            raise ConflictError("Brakuje miejsca na drugą kopię klastra i przebudowę indeksów.")
    return mp, guard["mount"]["uuid"], app, files


def plan(runner, action):
    if action not in ("migrate-v4","migrate-pg19"):
        raise ConflictError("Nieznany rodzaj migracji.")
    mp, uuid, app, _ = verified_source(runner,action)
    return dict(uuid=uuid, mount=str(mp), version=app["version"], external=app["external"],
                target=load_immich_versions()["default_version"] if action=="migrate-v4" else "19",
                db="14", backup=str(get_backup_dir()))


def sql_backup(runner, folder, env):
    sql = folder/"immich-postgres.sql"
    runner.dump(["docker","exec","immich_postgres","pg_dumpall","-c","-U",env["DB_USERNAME"]],sql,timeout=7200)
    with sql.open("rb") as stream:
        digest = hashlib.file_digest(stream,"sha256").hexdigest()
        stream.seek(max(0,sql.stat().st_size-8192))
        if b"PostgreSQL database cluster dump complete" not in stream.read():
            raise ConflictError("Brak potwierdzenia zakończenia zrzutu SQL. Migrację zatrzymano.")
    return dict(name=sql.name,size=sql.stat().st_size,sha256=digest)


def compose(root, hw):
    cmd = ["docker","compose","--project-directory",str(root),"--project-name","immich",
           "--env-file",str(root/".env"),"-f",str(root/"compose.yaml")]
    if hw:
        cmd.extend(["-f",str(root/"compose.hwaccel.yaml")])
    return cmd


def write_stack(root, env, hw):
    ensure_dir(root)
    paths = [root/"compose.yaml"]
    if hw:
        paths.append(root/"compose.hwaccel.yaml")
    for path in paths:
        atomic_write_text(path,(get_plugin_root()/"stacks/immich"/path.name).read_text())
    atomic_write_text(root/".env",render_dotenv(env))
    return paths


def migrate(runner, action, payload, log):
    if action not in ("migrate-v4","migrate-pg19") or payload.get("confirmed") is not True:
        raise SecurityError("Wymagane osobne potwierdzenie migracji.")
    with operation_lock("immich"), operation_lock("storage"), operation_lock("docker"), operation_lock("backup"):
        log("1/7 Sprawdzanie projektu, dysku, wersji i miejsca…")
        mp, uuid, app, files = verified_source(runner,action)
        if not uuid or any(payload.get(k)!=v for k,v in (("uuid",uuid),("version",app["version"]),("external",app["external"]))):
            raise ConflictError("Stan instalacji zmienił się. Sprawdź plan jeszcze raz.")
        meta = load_immich_versions()
        pg = action=="migrate-pg19"
        root = stack_dir_for("immich")
        external = app["external"]
        old = parse_dotenv(files[".env"])
        hw = external or "compose.hwaccel.yaml" in files
        env = dict(old, IMMICH_CACHE_LOCATION=str(mp/"immich/cache"),
                   IMMICH_VERSION=recovered_version(old["IMMICH_VERSION"],app["version"]) if pg else meta["default_version"],
                   IMMICH_POSTGRES_IMAGE=meta["postgres_image"]+"-upgrade" if pg else meta["legacy_postgres_image"],
                   IMMICH_REDIS_IMAGE=old.get("IMMICH_REDIS_IMAGE",meta["redis_image"]),
                   IMMICH_PORT=str(validate_port(old.get("IMMICH_PORT",2283))))
        dest = get_backup_dir()
        dest.mkdir(mode=0o700,parents=True,exist_ok=True)
        if dest.resolve().is_relative_to(mp.resolve()) or shutil.disk_usage(dest).free < GIB:
            raise ConflictError("Sprawdź miejsce na kopię poza dyskiem Immich.")
        folder = Path(tempfile.mkdtemp(prefix="server-manager-backup-immich-",dir=dest))
        for name, body in files.items():
            atomic_write_text(folder/name,body)
        log("2/7 Sprawdzanie Compose i pobieranie obrazów przed przerwą…")
        staged = folder/"target"
        write_stack(staged,env,hw)
        candidate = compose(staged,hw)
        runner.run([*candidate,"config","-q"],timeout=30)
        runner.run([*candidate,"pull"],timeout=2400,log=log)
        if pg:
            runner.run(["docker","pull",meta["postgres_image"]],timeout=1800,log=log)
        def guard():
            current = verify_mount_guard(runner,app="immich",min_free_bytes=3*GIB)
            if current["mount_point"]!=str(mp) or current["mount"]["uuid"]!=uuid:
                raise ConflictError("Zmieniono dysk danych.")
        guard()
        _, _, live, checked = verified_source(runner, action)
        if (live["version"] != app["version"] or live["external"] != external
                or live["autostart"] != app["autostart"] or files!=checked or {c["id"] for c in app["containers"]}!={c["id"] for c in live["containers"]}):
            raise ConflictError("Projekt zmienił się w czasie pobierania.")
        log("3/7 Wstrzymywanie zapisu zdjęć i wykonywanie kopii bazy…")
        writers = ["immich_server","immich_machine_learning"]
        try:
            runner.run(["docker","stop","-t","90",*writers],timeout=210)
            guard()
            artifact = sql_backup(runner,folder,old)
            atomic_write_json(folder/"backup-manifest.json",dict(scope="immich",bundle_dir=str(folder),
                created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),artifacts=[artifact]))
            guard()
            if source(app)!=files:
                raise ConflictError("Konfiguracja zmieniła się podczas tworzenia kopii.")
        except Exception:
            guard()
            log("Przerwano przed zmianą wersji. Wznawianie dotychczasowych kontenerów…")
            runner.run(["docker","start",*writers],timeout=150)
            raise
        log(f"4/7 Kopia konfiguracji i SQL z sumą SHA-256 w {folder}. Zatrzymywanie pozostałych usług…")
        log("W razie błędu sprawdź logi i kopię. Nie cofaj samodzielnie wersji obrazów.")
        if external:
            runner.run(["docker","stop","-t","90","immich_redis","immich_postgres"],timeout=210)
        else:
            runner.run(["systemctl","stop",UNIT],timeout=180)
            runner.run([*compose(root,hw),"stop"],timeout=240)
        guard()
        (mp/"immich/cache").mkdir(exist_ok=True)
        paths = write_stack(root,env,hw)
        cmd = compose(root,hw)
        if external:
            install_systemd_unit(runner,"immich",stack_dir=root,mount_point=str(mp),compose_files=paths)
        if pg:
            log("5/7 Migracja PostgreSQL 14 do 19. Nie wyłączaj serwera. Poprzedni klaster pozostanie w 14.bak.")
            runner.run([*cmd,"up","-d","--no-deps","--pull","never","database"],timeout=180,log=log)
            for attempt in range(1440):
                result = runner.run(["docker","exec","immich_postgres","psql","-X","-U",env["DB_USERNAME"],
                    "-d",env["DB_DATABASE_NAME"],"-Atc","SHOW server_version_num"],check=False,timeout=20)
                if (not result.returncode and result.stdout.strip().startswith("19")
                        and inspect_data_directory(mp)["immich"]["postgres_version"]=="19"
                        and (mp/"immich/postgres/14.bak/PG_VERSION").is_file()):
                    break
                if attempt%12==0:
                    log(f"Oczekiwanie na PostgreSQL 19. Minęło około {attempt//12} min. Szczegóły w logach immich_postgres.")
                time.sleep(5)
            else:
                raise ConflictError("Nie potwierdzono migracji. Sprawdź logi PostgreSQL i kopię. Nie uruchamiaj starszego obrazu.")
            guard()
            check_cluster(mp, "19")
            env["IMMICH_POSTGRES_IMAGE"] = meta["postgres_image"]
            atomic_write_text(root/".env",render_dotenv(env))
        else:
            log("5/7 Przygotowano Immich v4. PostgreSQL pozostaje w wersji 14.")
        guard()
        log("6/7 Uruchamianie kontenerów i kontrola gotowości…")
        runner.run([*cmd,"up","-d","--no-build","--pull","never","--wait","--wait-timeout","1200"],
                   timeout=1300,log=log)
        guard()
        runner.run(["systemctl","start",UNIT],timeout=380,log=log)
        if external:
            runner.run(["systemctl","enable",UNIT],timeout=30)
        after = get_app_status(runner,"immich")
        if (after["external"] or after["runtime_state"]!="running" or after["health"]!="healthy"
                or len(after["containers"])!=4 or tag(after["version"])!=tag(env["IMMICH_VERSION"])):
            raise ConflictError("Sprawdź wersję i logi po migracji. Nie cofaj automatycznie obrazu bazy.")
        guard()
        cfg = load_config()
        cfg["apps"]["immich"].update(installed=True,managed=True,version=env["IMMICH_VERSION"],
            compose_dir=str(root),port=int(env["IMMICH_PORT"]),hwaccel="vaapi" if hw else "none",
            autostart=True if external else app["autostart"],last_updated=time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()))
        save_config(cfg)
        sync_portable_manifest(cfg,mount_point=mp)
        atomic_write_text(portable_dir(mp)/"secrets/immich.env",render_dotenv(env))
        atomic_write_text(portable_dir(mp)/"stacks/immich-compose.yaml",paths[0].read_text())
        log("7/7 Sprawdź logowanie, zdjęcia, wyszukiwanie i pobierz aktualny prywatny ZIP.")
        return dict(version=after["version"],backup=str(folder),postgres="19" if pg else "14")
