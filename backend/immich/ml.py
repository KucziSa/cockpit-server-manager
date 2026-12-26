"""Repair only the ML service of a recognised, running Immich stack."""
from pathlib import Path

from ..apps.manager import get_app_status, stack_dir_for
from ..core.config import get_backup_dir, get_plugin_root, portable_dir
from ..core.errors import ConflictError
from ..core.files import atomic_write_text, backup_file, parse_dotenv
from ..core.locks import operation_lock
from ..docker.manager import check_project_ownership
from ..storage.guard import verify_mount_guard
from .migration import compose, source
from .settings import is_legacy_compose

ML = "immich-machine-learning"
PING = """fetch('http://immich-machine-learning:3003/ping',
 {signal:AbortSignal.timeout(5000),redirect:'error'})
 .then(async r=>{if(!r.ok || !/^"?pong"?$/.test((await r.text()).trim()))process.exit(1)})
 .catch(()=>process.exit(1))"""


def reachable(runner):
    return runner.run(["docker", "exec", "immich_server", "node", "-e", PING],
                      check=False, timeout=12).returncode == 0


def repair_ml(runner, payload, log):
    with operation_lock("immich"), operation_lock("storage"):
        def guard():
            state = verify_mount_guard(runner, app="immich")
            if not payload.get("uuid") or state["mount"]["uuid"] != payload["uuid"]:
                raise ConflictError("Zmieniono dysk danych. Odśwież panel.")
            return Path(state["mount_point"])

        if payload.get("confirmed") is not True:
            raise ConflictError("Potwierdź sprawdzenie i naprawę Machine Learning.")
        mp = guard()
        check_project_ownership(runner, "immich")
        app = get_app_status(runner, "immich")
        root = stack_dir_for("immich")
        if (app["external"] or not app["unit_loaded"] or app["runtime_state"] != "running"
                or root.resolve() != root or len(app["containers"]) != 4):
            raise ConflictError("Wymagana jest działająca instalacja Immich zarządzana przez wtyczkę.")
        services = {c["compose_service"]: c for c in app["containers"]}
        if (set(services) != {"immich-server", ML, "redis", "database"}
                or services[ML]["name"] != "immich_machine_learning"
                or services["immich-server"]["name"] != "immich_server"
                or any(c["compose_working_dir"] != str(root) or c["compose_project"] != "immich"
                       or not c["managed"] for c in app["containers"])):
            raise ConflictError("Nie potwierdzono pochodzenia kontenerów Immich.")
        files = source(app)
        template = get_plugin_root() / "stacks/immich"
        current = (template / "compose.yaml").read_text()
        old = files["compose.yaml"]
        hw = "compose.hwaccel.yaml" in files
        if ((old != current and not is_legacy_compose(old.encode()))
                or (hw and files["compose.hwaccel.yaml"] != (template / "compose.hwaccel.yaml").read_text())):
            raise ConflictError("Niestandardowy Compose. Porównaj konfigurację z szablonem wtyczki.")
        log("Sprawdzanie połączenia z immich_server do immich-machine-learning:3003…")
        if reachable(runner):
            log("Machine Learning odpowiada na porcie 3003. Bez zmian.")
            return {"changed": False}
        env = parse_dotenv(files[".env"])
        image = services[ML]["image"]
        if image != "ghcr.io/immich-app/immich-machine-learning:" + env.get("IMMICH_VERSION", ""):
            raise ConflictError("Wersja obrazu ML różni się od wersji w .env.")
        local = runner.run(["docker", "image", "inspect", "-f", "{{.Id}}", image], timeout=15)
        live = runner.run(["docker", "inspect", "-f", "{{.Image}}", services[ML]["id"]], timeout=15)
        if not local.stdout.strip() or local.stdout.strip() != live.stdout.strip():
            raise ConflictError("Lokalny obraz ML różni się od działającego. Sprawdź wersje.")
        path = root / "compose.yaml"
        copy = portable_dir(mp) / "stacks/immich-compose.yaml"
        if copy.resolve() != copy or (copy.exists() and copy.read_text() not in (old, current)):
            raise ConflictError("Sprawdź przenośną kopię Compose na dysku danych.")
        cmd = compose(root, hw)
        up = [*cmd, "up", "-d", "--no-deps", "--no-build", "--pull", "never",
              "--force-recreate", "--wait", "--wait-timeout", "150", ML]
        if guard() != mp or source(app) != files:
            raise ConflictError("Zmieniono konfigurację podczas sprawdzania.")
        backup = backup_file(path, get_backup_dir() / "immich", prefix="before-ml-")
        log(f"Kopia konfiguracji w {backup}")
        started = False
        try:
            if old != current:
                atomic_write_text(path, current)
            runner.run([*cmd, "config", "--quiet"], timeout=30)
            if guard() != mp or source(app) != {**files, "compose.yaml": current}:
                raise ConflictError("Zmieniono konfigurację przed uruchomieniem.")
            log("Odtwarzanie wyłącznie kontenera Machine Learning z lokalnego obrazu…")
            started = True
            runner.run(up, timeout=210, log=log)
            if not reachable(runner):
                raise ConflictError("Brak odpowiedzi ML na porcie 3003. Sprawdź logi kontenera.")
        except Exception:
            if old != current and source(app) == {**files, "compose.yaml": current}:
                atomic_write_text(path, old)
                if started and guard() == mp:
                    log("Przywracanie poprzedniej konfiguracji ML…")
                    runner.run(up, timeout=210, log=log)
            raise
        if guard() != mp or copy.resolve() != copy or (copy.exists() and copy.read_text() not in (old, current)):
            raise ConflictError("ML działa. Sprawdź przenośną kopię Compose przed jej aktualizacją.")
        atomic_write_text(copy, current)
        log("Immich otrzymał odpowiedź pong z portu 3003. Sprawdź wyszukiwanie inteligentne.")
        return {"changed": True, "backup": str(backup)}
