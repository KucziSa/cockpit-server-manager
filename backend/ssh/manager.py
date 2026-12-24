"""OpenSSH status, service controls and reversible extra listener for Debian."""
import json
from pathlib import Path
import time
import uuid

from ..core.config import get_backup_dir, get_state_dir
from ..core.errors import ConflictError, SecurityError, ValidationError
from ..core.files import atomic_write_json, atomic_write_text, backup_file, read_json
from ..core.locks import operation_lock
from ..core.validation import validate_port, redact_secrets

DROP_IN = Path("/etc/ssh/sshd_config.d/00-server-manager-ports.conf")
MARKER = "# Managed by server-manager (additional SSH ports)\n"


def _unit(runner, unit):
    output = runner.run(["systemctl", "show", unit, "--property=LoadState,ActiveState,UnitFileState"],
                        check=False, timeout=10).stdout
    props = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
    return {"active": props.get("ActiveState") == "active", "enabled": props.get("UnitFileState") == "enabled",
            "loaded": props.get("LoadState") == "loaded"}


def _effective(runner):
    cfg = {}
    runner.run(["/usr/sbin/sshd", "-t"], timeout=15)
    for line in runner.run(["/usr/sbin/sshd", "-T"], timeout=15).stdout.splitlines():
        key, _, value = line.partition(" ")
        if key in ("port", "listenaddress", "passwordauthentication", "pubkeyauthentication", "permitrootlogin",
                   "allowusers", "denyusers", "allowgroups", "denygroups", "maxauthtries", "maxsessions"):
            cfg.setdefault(key, []).append(value)
    return cfg


def _sockets(runner, listening):
    result = runner.run(["ss", "-H", "-ltnp" if listening else "-tnp"], timeout=10)
    return [line for line in result.stdout.splitlines() if '"sshd' in line]


def _pending():
    return get_state_dir() / "ssh-pending.json"


def status(runner):
    package = runner.run(["dpkg-query", "-W", "-f=${db:Status-Status} ${Version}", "openssh-server"],
                         timeout=10, check=False)
    installed = package.returncode == 0 and package.stdout.startswith("installed ")
    version = package.stdout.split()[-1] if installed else ""
    policy = runner.run(["apt-cache", "policy", "openssh-server"], timeout=15, check=False)
    candidate = next((v.split(":", 1)[1].strip() for v in policy.stdout.splitlines() if v.strip().startswith("Candidate:")), "")
    service, socket = _unit(runner, "ssh.service"), _unit(runner, "ssh.socket")
    result = {"installed": installed, "version": version, "candidate": candidate,
              "running": service["active"] or socket["active"], "autostart": service["enabled"] or socket["enabled"],
              "service": service, "socket": socket, "settings": {}, "sessions": [], "listeners": [],
              "pending": read_json(_pending(), default=None), "config_files": [], "addresses": []}
    if not installed:
        return result
    result["config_files"] = [str(p) for p in [Path("/etc/ssh/sshd_config"), *sorted(DROP_IN.parent.glob("*.conf"))] if p.is_file()]
    try:
        result["settings"] = _effective(runner)
    except Exception as exc:
        result["config_error"] = str(exc)
    if runner.which("ss"):
        result["sessions"] = _sockets(runner, False)
        result["listeners"] = _sockets(runner, True)
    if runner.which("ip"):
        links = runner.run(["ip", "-j", "address", "show", "up"], timeout=10, check=False)
        for link in json.loads(links.stdout or "[]"):
            for addr in link.get("addr_info", []):
                if addr.get("scope") == "global":
                    result["addresses"].append({"interface": link["ifname"], "ip": addr["local"]})
    return result


def package_action(runner, action, log):
    with operation_lock("apt"), operation_lock("ssh"):
        _require_idle()
        state = status(runner)
        if action == "install" and state["installed"]:
            return {"installed": True, "version": state["version"]}
        if action == "update" and not state["installed"]:
            raise ConflictError("Najpierw zainstaluj OpenSSH Server.")
        runner.run(["apt-get", "update"], log=log, timeout=600)
        args = ["apt-get", "-y", "--no-remove", "-o", "Dpkg::Options::=--force-confold", "install"]
        if action == "update":
            args.append("--only-upgrade")
        runner.run([*args, "openssh-server"], log=log, timeout=1200)
        return {"installed": True, "version": status(runner)["version"]}


def _require_idle():
    if _pending().exists():
        raise ConflictError("Najpierw zatwierdź lub wycofaj zmianę portu SSH.")


def _rollback(runner, pending):
    if DROP_IN.is_symlink() or (DROP_IN.exists() and DROP_IN.read_text() != pending["proposed"]):
        raise ConflictError("Plik portów zmieniono poza wtyczką. Sprawdź go przed wycofaniem.")
    if pending["original"] is None:
        DROP_IN.unlink(missing_ok=True)
    else:
        atomic_write_text(DROP_IN, pending["original"])
    _effective(runner)
    runner.run(["systemctl", "reload", "ssh.service"])
    _pending().unlink(missing_ok=True)
    return {"restored": True}


def _check_ports(runner, ports):
    effective = _effective(runner)
    if set(map(int, effective.get("port", []))) != set(ports):
        raise ConflictError("Ustawienia systemowe pomijają lub zmieniają wybrane porty SSH.")
    return effective


def _verify_listeners(runner, ports):
    listeners = _sockets(runner, True)
    for port in ports:
        if not any(len(line.split()) >= 4 and line.split()[3].endswith(f":{port}") for line in listeners):
            raise ConflictError(f"Nie potwierdzono nasłuchu SSH na porcie {port}.")


def _trial(runner, data):
    _require_idle()
    port = validate_port(data.get("port"))
    state = status(runner)
    if not state["service"]["active"] or state["socket"]["active"] or state["socket"]["enabled"]:
        raise ConflictError("Dodanie portu wymaga aktywnej ssh.service bez aktywacji gniazdem.")
    if not (_unit(runner, "cockpit.socket")["active"] or _unit(runner, "cockpit.service")["active"]):
        raise SecurityError("Nie potwierdzono aktywnego Cockpita.")
    ports = list(map(int, state["settings"].get("port", [])))
    if not ports or not state["listeners"] or not DROP_IN.parent.is_dir():
        raise ConflictError("Nie potwierdzono aktualnej konfiguracji SSH.")
    if port in ports or runner.run(["ss", "-H", "-ltn", "sport", "=", f":{port}"], timeout=10).stdout.strip():
        raise ConflictError("Port jest zajęty.")
    if DROP_IN.is_symlink():
        raise SecurityError("Plik wtyczki jest dowiązaniem.")
    original = DROP_IN.read_text() if DROP_IN.exists() else None
    if original is not None and not original.startswith(MARKER):
        raise ConflictError("Ten plik nie należy do wtyczki.")
    # Preserve default port 22, which stops being implicit once Port appears.
    proposed = (original or MARKER) + ('' if original or 22 not in ports else 'Port 22\n') + f"Port {port}\n"
    token = uuid.uuid4().hex
    pending = {"id": token, "port": port, "ports": [*ports, port], "expires": time.time() + 180,
               "original": original, "proposed": proposed}
    backup_file(DROP_IN, get_backup_dir() / "ssh")
    cli = Path(__file__).resolve().parents[1] / "cli.py"
    runner.run(["systemd-run", "--on-active=180s", "--timer-property=AccuracySec=1s",
                "--unit=server-manager-ssh-" + token, "/usr/bin/python3", str(cli), "ssh", "rollback", token])
    atomic_write_json(_pending(), pending)
    try:
        atomic_write_text(DROP_IN, proposed)
        _check_ports(runner, pending["ports"])
        runner.run(["systemctl", "reload", "ssh.service"])
        _verify_listeners(runner, pending["ports"])
    except Exception:
        _rollback(runner, pending)
        raise
    return {"pending": True, "port": port}


def manage(runner, action, data):
    if action == "status":
        return status(runner)
    if action == "logs":
        return {"logs": redact_secrets(runner.run(["journalctl", "--no-pager", "-u", "ssh.service", "-u", "ssh.socket", "-n", "150"]).stdout)}
    with operation_lock("ssh", blocking=action == "rollback"):
        if action in ("confirm", "rollback"):
            pending = read_json(_pending())
            if not pending or pending["id"] != data.get("id"):
                return {"changed": False}
            if action == "rollback" or time.time() >= pending["expires"]:
                return _rollback(runner, pending)
            if data.get("login_tested") is not True:
                raise SecurityError("Potwierdź udane logowanie w osobnej sesji.")
            _check_ports(runner, pending["ports"])
            _verify_listeners(runner, pending["ports"])
            _pending().unlink()
            return {"confirmed": True}
        _require_idle()
        if action == "add-port":
            return _trial(runner, data)
        if action not in ("start", "stop", "restart", "reload", "enable", "disable"):
            raise ValidationError("Nieznane działanie SSH.")
        state = status(runner)
        if not state["installed"]:
            raise ConflictError("Nie zainstalowano serwera SSH.")
        if action in ("stop", "restart", "disable") and data.get("confirmed") is not True:
            raise SecurityError("Wymagane potwierdzenie alternatywnego dostępu administracyjnego.")
        if action in ("stop", "restart") and (state["sessions"] or not runner.which("ss")):
            raise ConflictError("Zakończ połączenia SSH przed zatrzymaniem lub restartem.")
        socket = state["socket"]
        units = ["ssh.socket" if socket["active"] or socket["enabled"] else "ssh.service"]
        if action in ("reload", "restart"):
            _effective(runner)
        if action == "reload":
            units = ["ssh.service"]
        if action == "stop" or action == "disable":
            key = "active" if action == "stop" else "enabled"
            units = [u for u in ("ssh.socket", "ssh.service") if state[u.split(".")[1]][key]]
        if units:
            runner.run(["systemctl", action, *units], timeout=60)
        return {"changed": bool(units)}
