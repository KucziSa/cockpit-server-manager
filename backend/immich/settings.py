"""Public recovery hints and private values for the managed Immich stack."""
import hashlib
import re
from pathlib import Path

from ..core.config import get_config_dir, load_config, portable_dir
from ..core.errors import ConflictError, ValidationError
from ..core.files import parse_dotenv
from ..core.validation import validate_password

VERSION = re.compile(r"v?([234])(?:\.([0-9]+)\.([0-9]+))?")


def is_legacy_compose(raw: bytes) -> bool:
    """Exact unmodified Immich template from Procesy v0.1.0 through v0.4.3."""
    return hashlib.sha256(raw).hexdigest() == "1b4fcb3e56f3c5fd3c71e1b7a42c881030663a4912eb5b90488a9a2474b0837a"


def tag(value):
    match = VERSION.fullmatch(str(value).strip())
    if not match:
        raise ValidationError("Podaj wersję Immich, np. v3.2.2, albo kanał v3.")
    return "v" + match[0].lstrip("v")


def compatible(a, b):
    a, b = tag(a), tag(b)
    return a == b or a.split(".")[0] == b.split(".")[0] and ("." not in a or "." not in b)


def credentials(password, username, database, recovering):
    for identifier in (username, database):
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,62}", identifier):
            raise ValidationError("Nazwa bazy i użytkownik mogą zawierać litery, cyfry i podkreślenie.")
    if recovering and not password:
        raise ValidationError("Podaj dotychczasowe hasło bazy PostgreSQL. Nie wpisuj hasła do zdjęć.")
    if password:
        validate_password(password, "hasło PostgreSQL", min_len=1 if recovering else 12)
        if not recovering and not re.fullmatch("[a-zA-Z0-9]+", password):
            raise ValidationError("Użyj liter i cyfr lub zostaw puste pole, aby wygenerować hasło.")


def verify_connection(runner, version):
    # Check the live server as well as PG_VERSION on the host. Connect via
    # the Compose network using the container's own credentials, never a secret in argv.
    live = runner.run(["docker","exec","immich_postgres","sh","-ec",
                       'export PGPASSWORD="$POSTGRES_PASSWORD"; exec psql -X -w -h immich_postgres '
                       '-U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SHOW server_version_num"'],
                      check=False, timeout=30)
    if live.returncode or not live.stdout.strip().startswith(version):
        raise ConflictError("Nie udało się potwierdzić dostępu do PostgreSQL "+version+". Sprawdź poprzednie dane bazy.")


def database_release(runner, requested, pg):
    """Recover only the release recorded by Immich, never a floating image."""
    result = runner.run([
        "docker", "exec", "immich_postgres", "sh", "-ec",
        'export PGPASSWORD="$POSTGRES_PASSWORD" PGOPTIONS="-c default_transaction_read_only=on"; '
        'exec psql -X -w -h immich_postgres -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "$1"',
        "version-check",
        'SELECT version FROM public.version_history ORDER BY "createdAt" DESC NULLS LAST LIMIT 1',
    ], check=False, timeout=30)
    value = result.stdout.strip()
    if result.returncode or not re.fullmatch(r"v?[234]\.[0-9]{1,6}\.[0-9]{1,6}", value):
        raise ConflictError("Nie udało się potwierdzić wersji Immich w historii bazy. "
                            "Sprawdź nazwę bazy, dostęp do version_history i kopię danych. Start zablokowany.")
    release = tag(value)
    if pg == "19" and not release.startswith("v4."):
        raise ConflictError("Historia wersji Immich jest niezgodna z PostgreSQL 19. Sprawdź kopię.")
    if requested and not compatible(release, requested):
        raise ConflictError(f"Baza zapisała Immich {release}, a wpisano {requested}. "
                            "Pozostaw pole wersji puste lub wpisz wersję z bazy i ponów odzyskiwanie.")
    return release


def check_cluster(mp, version):
    root = mp/"immich/postgres"
    cluster = root if version == "14" else root/"19"
    if (version not in ("14", "19") or (root/"19.tmp").exists()
            or (version == "14" and ((root/"19").exists() or (root/"14.bak").exists()))
            or not (cluster/"PG_VERSION").is_file() or not (cluster/"base").is_dir()
            or not (cluster/"global/pg_control").is_file()
            or any((cluster/name).is_symlink() for name in (".","PG_VERSION","base","global","global/pg_control"))):
        raise ConflictError("Niepełny lub niejednoznaczny klaster PostgreSQL. Sprawdź kopię i katalog danych.")


def saved_settings(mp, scan):
    cfg = load_config()
    saved = ((scan["portable_manifest"] or {}).get("apps") or {}).get("immich") or {}
    local = cfg["apps"]["immich"]
    private = {}
    if scan["immich"]["found"]:
        for path in (portable_dir(mp)/"secrets/immich.env", get_config_dir()/"stacks/immich/.env"):
            if path.is_file() and not path.is_symlink() and path.stat().st_size <= 131072:
                values = parse_dotenv(path.read_text())
                if (values.get("DB_DATA_LOCATION", str(mp/"immich/postgres")) == str(mp/"immich/postgres")
                        and values.get("UPLOAD_LOCATION", str(mp/"immich/library")) == str(mp/"immich/library")):
                    private = values
                    break
    recorded = saved.get("version") or private.get("IMMICH_VERSION") or local.get("version") or ""
    return recorded, private


def public_settings(mp, scan):
    state = scan["immich"]
    version, private = saved_settings(Path(mp), scan)
    return dict(pg=state["postgres_version"], library=state["library_present"] and not state["legacy_upload_dir"],
                previous=version if state["found"] else "", has_password=bool(private.get("DB_PASSWORD")),
                username=private.get("DB_USERNAME","postgres"), database=private.get("DB_DATABASE_NAME","immich"),
                port=private.get("IMMICH_PORT",""))


def recovered_version(recorded, supplied):
    if not recorded and not supplied:
        raise ConflictError("Podaj poprzednią wersję Immich. Numer PostgreSQL nie identyfikuje aplikacji.")
    if recorded and supplied and not compatible(recorded, supplied):
        raise ConflictError("Podana wersja Immich różni się od zapisanej wersji.")
    return tag(recorded if "." in recorded else supplied or recorded)


def private_export(runner, payload):
    """Only for an explicit interactive administrator request, never inside a job."""
    from ..apps.manager import get_app_status, stack_dir_for
    from ..apps.existing import _verify_files
    from ..core.errors import SecurityError
    from ..core.locks import operation_lock
    from ..storage.guard import verify_mount_guard

    app = payload.get("app")
    if app not in ("immich","seafile") or payload.get("confirmed") is not True:
        raise SecurityError("Potwierdź pobranie prywatnej konfiguracji.")
    with operation_lock(app), operation_lock("storage"):
        guard = verify_mount_guard(runner, app=app, check_writable=False, min_free_bytes=0)
        status = get_app_status(runner, app)
        if status["external"]:
            _, raw, env, _ = _verify_files(app, status["containers"])
            items = {"docker-compose.yml":raw.decode(), ".env":env.decode()}
        else:
            root = stack_dir_for(app)
            if root.is_symlink() or not status["installed"] or Path(status["compose_dir"]) != root:
                raise ConflictError("Brak zainstalowanego projektu.")
            items = {}
            for name in (".env","compose.yaml","compose.hwaccel.yaml"):
                path = root/name
                if name=="compose.hwaccel.yaml" and not path.exists():
                    continue
                if not path.is_file() or path.is_symlink() or path.stat().st_size>131072:
                    raise ConflictError("Nie można odczytać bieżącej konfiguracji.")
                items[name] = path.read_text()
        items["ODZYSKIWANIE.txt"] = (
            f"Aplikacja {app} • wersja {status['version']} • port {status['port']}\n"
            f"Dysk {guard['mount_point']} • UUID {guard['mount']['uuid']}\n"
            f"PostgreSQL {(status.get('setup') or {}).get('pg') or 'sprawdź PG_VERSION'}\n"
            "Poufne hasła są w pliku .env. Zachowaj też oddzielnie konto administratora.\n"
            "ZIP nie zawiera bazy ani plików użytkowników. Zachowaj zrzut SQL i bibliotekę.\n"
            "Wybierz dysk bez formatowania i odzyskaj aplikację w panelu.\n")
        return {"files":{app+"/"+key:value for key,value in items.items()}}
