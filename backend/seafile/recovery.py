"""Read-only evidence for recovering a Seafile stack after a Debian reinstall."""
from pathlib import Path
import re

from ..core.config import portable_dir
from ..core.errors import ConflictError
from ..core.files import parse_dotenv

REQUIRED = ("MYSQL_ROOT_PASSWORD", "MYSQL_PASSWORD", "SEAFILE_JWT", "ONLYOFFICE_JWT", "ONLYOFFICE_DB_PASSWORD")
SF_PATTERN = r"13\.0\.(?:0|[1-9][0-9]{0,3})"
OO_PATTERN = r"8\.(?:1\.0\.1|3\.3)"
SF_LOG = re.compile(r'^[ \t]*File "/opt/seafile/seafile-server-(\d{1,3}\.\d{1,3}\.\d{1,4})/seahub/', re.M)
OO_LOG = re.compile(r'\bVersion: (\d{1,3}\.\d{1,3}\.\d{1,4})\. Build: (\d{1,6})\b')


def read_tail(root, relative, limit=524288, *, whole=False):
    path = root / relative
    if path.is_symlink():
        raise ConflictError("Odmowa odczytu dowiązania w danych Seafile.")
    if not path.exists():
        return ""
    if path.resolve() != path or not path.is_file() or path.stat().st_dev != root.stat().st_dev:
        raise ConflictError("Sprawdź dowiązania i punkty montowania plików odzyskiwania Seafile.")
    size = path.stat().st_size
    if whole and size > limit:
        raise ConflictError("Za duży plik konfiguracyjny Seafile.")
    with path.open("rb") as stream:
        stream.seek(max(0, size-limit))
        return stream.read(limit).decode("utf-8", errors="replace")


def saved_values(root):
    path = portable_dir(root) / "secrets/seafile.env"
    values = parse_dotenv(read_tail(root, path.relative_to(root), 131072, whole=True))
    if values.get("DATA_ROOT", str(root)) != str(root):
        raise ConflictError("Zachowany plik Seafile wskazuje inny katalog danych.")
    return values


def _version(label, saved, image, repo, observed, pattern):
    versions = set()
    for candidate in (saved, image.removeprefix(repo + ":") if isinstance(image,str) else None):
        if candidate:
            if not isinstance(candidate, str) or not re.fullmatch(pattern, candidate):
                raise ConflictError(f"Nieobsługiwana wersja {label}. Sprawdź manifest i plik .env.")
            versions.add(candidate)
    if image and (not isinstance(image,str) or not image.startswith(repo + ":")):
        raise ConflictError(f"Nieznane źródło obrazu {label}.")
    if len(versions) > 1:
        raise ConflictError(f"Różne wersje {label} w manifeście i pliku .env.")
    version = next(iter(versions), "")
    if observed and not re.fullmatch(pattern, observed):
        raise ConflictError(f"Log {label} wskazuje nieobsługiwaną wersję. Sprawdź oryginalny Compose.")
    if version and observed and tuple(map(int,version.split("."))) < tuple(map(int,observed.split("."))):
        raise ConflictError(f"Log {label} wskazuje nowszą wersję niż konfiguracja. Cofnięcie zablokowane.")
    return version or observed


def inspect_recovery(root, scan, meta):
    """Return displayable hints only. Never return log lines, paths from logs or secrets."""
    root = Path(root)
    state = scan["seafile"]
    if not state["data_present"] or not state["mysql_present"] or not state["seahub_settings_present"]:
        raise ConflictError("Niekompletne dane Seafile. Sprawdź bibliotekę, konfigurację i bazę.")
    if not state["mariadb_version"].startswith(meta["mariadb_image"].split(":")[1] + "."):
        raise ConflictError("Nie potwierdzono zgodności wersji MariaDB z tym zestawem.")
    if state["onlyoffice_postgres_version"] != meta["onlyoffice_postgres_image"].split(":")[1]:
        raise ConflictError("Nie potwierdzono zgodności PostgreSQL OnlyOffice.")
    manifest = scan["portable_manifest"] or {}
    if manifest.get("corrupted"):
        raise ConflictError("Uszkodzony manifest dysku. Sprawdź kopię przed odzyskaniem.")
    saved = (manifest.get("apps") or {}).get("seafile") or {}
    env = saved_values(root)
    sf_log = []
    for log in ("seahub.log", "seafile-monitor.log"):
        entries = SF_LOG.findall(read_tail(root, "seafile/data/seafile/logs/" + log))
        if entries:
            sf_log.append(entries[-1])
    oo_log = OO_LOG.findall(read_tail(root, "seafile/onlyoffice/logs/documentserver/docservice/out.log"))
    # Build numbers are not Docker tags. Map only the known legacy Compose release.
    oo = ""
    if oo_log:
        release, build = oo_log[-1]
        if release=="8.1.0" and build!="169":
            raise ConflictError("Nieznany build OnlyOffice 8.1.0. Sprawdź tag obrazu w starym Compose.")
        oo = "8.1.0.1" if release=="8.1.0" else release
    # Monitor logs can survive a patch upgrade. Never choose an older image.
    observed_sf = max(sf_log, key=lambda value: tuple(map(int,value.split("."))), default="")
    sf = _version("Seafile", saved.get("version"), env.get("SEAFILE_IMAGE",""),
                  meta["seafile_image_repo"], observed_sf, SF_PATTERN)
    office = _version("OnlyOffice", saved.get("onlyoffice_version"), env.get("ONLYOFFICE_IMAGE",""),
                      meta["onlyoffice_image_repo"], oo, OO_PATTERN)
    legacy = not (saved.get("version") and saved.get("onlyoffice_version"))
    if legacy:
        check_legacy_layout(root)
    return dict(seafile_version=sf, onlyoffice_version=office, legacy=legacy,
                missing=[name for name in REQUIRED if not env.get(name)])


def confirmed_versions(plan, supplied):
    """Recheck the preview against the mounted drive before writing any files."""
    fields = (("seafile_version","Seafile",SF_PATTERN), ("onlyoffice_version","OnlyOffice",OO_PATTERN))
    if supplied is None and not plan["legacy"]:
        return plan["seafile_version"], plan["onlyoffice_version"]
    if not isinstance(supplied,dict) or set(supplied) != {key for key,_,_ in fields}:
        raise ConflictError("Sprawdź i potwierdź wersje w zakładce Seafile przed odzyskaniem.")
    result = []
    for key,label,pattern in fields:
        value = supplied[key]
        if not isinstance(value,str) or not re.fullmatch(pattern,value):
            raise ConflictError(f"Podaj pełny, obsługiwany numer wersji {label} ze starej instalacji.")
        if plan[key] and plan[key] != value:
            raise ConflictError(f"Wykryta wersja {label} to {plan[key]}. Odśwież formularz i sprawdź dysk.")
        result.append(value)
    return tuple(result)


def public_recovery(root, scan, meta):
    try:
        return inspect_recovery(root, scan, meta)
    except ConflictError as exc:
        return {"error":exc.message}
    except (OSError, ValueError, RuntimeError, TypeError, AttributeError):
        return {"error":"Nie można odczytać danych odzyskiwania Seafile. Sprawdź pliki i uprawnienia."}


def check_legacy_layout(root):
    """Reject incomplete legacy volumes before Docker can initialise a fresh cluster."""
    for name in ("mysql/mysql","mysql/seafile_db","mysql/ccnet_db","mysql/seahub_db",
                 "onlyoffice/postgres/base","data/seafile/seafile-data"):
        folder = root/"seafile"/name
        if folder.resolve()!=folder or not folder.is_dir() or not any(folder.iterdir()):
            raise ConflictError(f"Brak kompletnego katalogu seafile/{name}. Sprawdź kopię danych.")
    for name in ("mysql/ibdata1","onlyoffice/postgres/global/pg_control","data/seafile/conf/seahub_settings.py"):
        file = root/"seafile"/name
        if file.resolve()!=file or not file.is_file() or not file.stat().st_size:
            raise ConflictError(f"Brak pliku seafile/{name}. Sprawdź kopię danych.")
