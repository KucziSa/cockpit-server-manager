"""Weekly power plan in the server's timezone, RTC ownership and Ethernet WoL."""
from __future__ import annotations

import contextlib
import datetime as dt
import ipaddress
import json
from pathlib import Path
import re
import time
from zoneinfo import ZoneInfo

from backend.core.config import get_config_dir, get_state_dir
from backend.core.errors import AppError, ConflictError, SecurityError, ValidationError
from backend.core.files import atomic_write_json, read_json
from backend.core.jobs import list_jobs
from backend.core.locks import VALID_LOCK_GROUPS, operation_lock

RTC = Path("/sys/class/rtc/rtc0")
NET = Path("/sys/class/net")
TIMER = "server-manager-power.timer"
UPTIME = Path("/proc/uptime")
ADJTIME = Path("/etc/adjtime")
LOCALTIME = Path("/etc/localtime")


def text(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def timezone():
    with LOCALTIME.open("rb") as stream:
        return ZoneInfo.from_file(stream)


def defaults():
    return {key: {"enabled": False, "time": hour, "days": list(range(7))}
            for key, hour in (("wake", "07:00"), ("off", "23:00"))}


def validate(plan):
    if not isinstance(plan, dict) or set(plan) != {"wake", "off"}:
        raise ValidationError("Brakuje ustawień włączenia lub wyłączenia.")
    for row in plan.values():
        if not isinstance(row, dict) or type(row.get("enabled")) is not bool:
            raise ValidationError("Nieprawidłowy stan harmonogramu.")
        days = row.get("days")
        if (not isinstance(days, list) or not 1 <= len(days) <= 7
                or any(type(i) is not int or not 0 <= i <= 6 for i in days)
                or len(set(days)) != len(days)):
            raise ValidationError("Wybierz przynajmniej jeden dzień tygodnia dla każdej godziny.")
        if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", str(row.get("time"))):
            raise ValidationError("Wpisz poprawną godzinę w formacie GG:MM.")
    wake, off = plan["wake"], plan["off"]
    if wake["enabled"] and off["enabled"]:
        minutes = lambda row: int(row["time"][:2]) * 60 + int(row["time"][3:])
        if any(((a-b)*1440 + minutes(wake) - minutes(off)) % 10080 < 5
               for a in wake["days"] for b in off["days"]):
            raise ValidationError("Zostaw co najmniej 5 minut od wyłączenia do kolejnego startu.")
    return plan


def upcoming(row, now):
    """First occurrence only on a repeated hour. Skip nonexistent local times."""
    if not row["enabled"]:
        return None
    clock = dt.time.fromisoformat(row["time"])
    for i in range(15):
        day = now.date() + dt.timedelta(days=i)
        if day.weekday() not in row["days"]:
            continue
        target = dt.datetime.combine(day, clock, now.tzinfo)
        stamp = int(target.timestamp())
        if stamp > now.timestamp() and dt.datetime.fromtimestamp(stamp, now.tzinfo) == target:
            return stamp
    raise ValidationError("Nie można ustalić terminu.")


def rtc_problem():
    if not (RTC / "wakealarm").is_file():
        return "Serwer nie udostępnia alarmu RTC (rtc0)."
    if text(ADJTIME).endswith("LOCAL"):
        return "Alarm wymaga zegara sprzętowego w trybie UTC."
    if text(RTC / "device/power/wakeup") == "disabled":
        return "Wybudzanie przez RTC jest wyłączone w systemie."
    raw = text(RTC / "since_epoch")
    if raw.isdigit() and abs(int(raw) - time.time()) > 120:
        return "Zegar RTC różni się od czasu systemowego o ponad 2 minuty."
    return ""


def alarm():
    path = RTC / "wakealarm"
    if not path.exists():
        return None
    return int(path.read_text().strip() or 0) or None


def program(target, owned):
    """Only clear an alarm we previously set. Check the kernel readback."""
    if target and (reason := rtc_problem()):
        raise ValidationError(reason)
    if not target and not owned:
        return None
    current = alarm()
    if current and current != owned:
        if target:
            raise ConflictError("RTC ma alarm ustawiony poza wtyczką. Pozostawiono go bez zmian.")
        return None
    if current == target:
        return target
    path = RTC / "wakealarm"
    try:
        if current:
            path.write_text("0\n")
        if target:
            path.write_text(f"{target}\n")
        if alarm() != target:
            raise ValidationError("Sprzęt nie potwierdził żądanej godziny RTC.")
    except (OSError, AppError) as exc:
        if current and current > time.time() and not alarm():
            path.write_text(f"{current}\n")
        raise ValidationError("Nie udało się potwierdzić alarmu RTC. Sprawdź zegar i zakres obsługiwanych dat.") from exc
    return target


def adapters(r):
    result = []
    tool = r.which("ethtool")
    addresses = {}
    if r.which("ip"):
        out = r.run(["ip", "-j", "-4", "addr"], check=False, timeout=5)
        for link in json.loads(out.stdout or "[]"):
            for addr in link.get("addr_info", []):
                if addr.get("scope") == "global" and addr.get("broadcast"):
                    addresses[link["ifname"]] = str(ipaddress.IPv4Address(addr["broadcast"]))
                    break
    for nic in sorted(NET.glob("*")):
        name, mac = nic.name, text(nic / "address").lower()
        if (not (nic / "device").exists() or (nic / "wireless").exists()
                or text(nic / "type") != "1" or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}", name)
                or not re.fullmatch(r"(?:[a-f0-9]{2}:){5}[a-f0-9]{2}", mac)):
            continue
        raw = r.run([tool, name], check=False, timeout=5).stdout if tool else ""
        flags = dict(re.findall(r"^\s*(Supports Wake-on|Wake-on):\s*([a-z]+)", raw, re.M))
        mode = flags.get("Wake-on", "")
        result.append(dict(name=name, mac=mac, broadcast=addresses.get(name, "255.255.255.255"),
                           supported="g" in flags.get("Supports Wake-on", "") and bool(mode) and "s" not in mode,
                           enabled="g" in mode, mode=mode, link=text(nic / "carrier") == "1"))
    return result


def apply_wol(r, nic, enabled):
    if not nic["supported"]:
        raise ValidationError("Nie można zmienić Wake on LAN na tej karcie.")
    mode = "g" if enabled else "d"
    if nic["mode"] == mode:
        return
    r.run([r.which("ethtool"), "-s", nic["name"], "wol", mode], timeout=10)
    if not any(n["mac"] == nic["mac"] and n["mode"] == mode for n in adapters(r)):
        raise ValidationError("Sterownik nie potwierdził zmiany Wake on LAN.")


def paths():
    return get_config_dir() / "power.json", get_state_dir() / "power-state.json"


def show(r):
    cfg, stat = paths()
    data, state = read_json(cfg, {}), read_json(stat, {})
    plan = validate(data.get("plan", defaults()))
    now = dt.datetime.now(timezone())
    def fmt(stamp):
        return dt.datetime.fromtimestamp(stamp, now.tzinfo).strftime("%d.%m.%Y %H:%M") if stamp else None
    actual = alarm()
    reason = rtc_problem()
    if actual and state.get("alarm") != actual:
        reason = "Inny program ustawił alarm RTC. Panel go nie nadpisze."
    synced = r.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"], check=False, timeout=5)
    return dict(plan=plan, wol=data.get("wol", {}), cards=adapters(r), ethtool=bool(r.which("ethtool")),
                epoch=int(now.timestamp()), now=now.strftime("%d.%m.%Y %H:%M:%S"), zone=str(LOCALTIME.resolve()).split("zoneinfo/")[-1],
                synced=synced.stdout.strip() == "yes", rtc_issue=reason, alarm=fmt(actual),
                next={k: fmt(upcoming(v, now)) for k, v in plan.items()},
                active=r.run(["systemctl", "is-active", TIMER], check=False).returncode == 0,
                last=state.get("last"), issue=state.get("issue"))


def save(r, action, payload):
    if payload.get("confirmed") is not True:
        raise SecurityError("Potwierdź zmianę ustawień zasilania.")
    with operation_lock("system"):
        cfg, stat = paths()
        data, state = read_json(cfg, {}), read_json(stat, {})
        original = state.copy()
        changed = None
        if action == "schedule":
            plan = validate(payload.get("plan"))
            now = dt.datetime.now(timezone())
            target = upcoming(plan["wake"], now)
            if plan["off"]["enabled"] and upcoming(plan["off"], now) - now.timestamp() < 60:
                raise ValidationError("Wybierz termin wyłączenia odległy o co najmniej minutę.")
            data.update(plan=plan, saved=int(now.timestamp()))
        else:
            changed = next((n for n in adapters(r) if n["name"] == payload.get("name")
                            and n["mac"] == payload.get("mac")), None)
            if not changed or not changed["supported"] or type(payload.get("enabled")) is not bool:
                raise ValidationError("Wybierz fizyczną kartę Ethernet i stan Wake on LAN.")
            data.setdefault("wol", {})[changed["mac"]] = payload["enabled"]
        r.run(["systemctl", "enable", "--now", TIMER], timeout=20)
        if changed:
            try:
                apply_wol(r, changed, payload["enabled"])
                atomic_write_json(cfg, data)
            except Exception:
                if changed["supported"]:
                    r.run([r.which("ethtool"), "-s", changed["name"], "wol", changed["mode"]], check=False)
                raise
        else:
            state["alarm"] = program(target, state.get("alarm"))
            state.pop("issue", None)
            try:
                atomic_write_json(stat, state)
                atomic_write_json(cfg, data)
            except Exception:
                program(original.get("alarm"), state["alarm"])
                atomic_write_json(stat, original)
                raise
    return {"saved": True}


def shutdown_if_due(r, plan, data, state, now):
    row = plan["off"]
    minute = now.strftime("%Y-%m-%d %H:%M")
    if (not row["enabled"] or now.fold or now.weekday() not in row["days"]
            or now.strftime("%H:%M") != row["time"] or state.get("handled") == minute
            or now.timestamp() - now.second <= data["saved"]):
        return
    state["handled"] = minute
    def record(msg):
        state["last"] = minute + " · " + msg
        atomic_write_json(paths()[1], state)

    try:
        with contextlib.ExitStack() as stack:
            for group in sorted(VALID_LOCK_GROUPS - {"system"}):
                stack.enter_context(operation_lock(group))
            if float(UPTIME.read_text().split()[0]) < 300:
                return record("Pominięto wyłączenie w ciągu 5 minut od startu.")
            if ((get_state_dir() / "ssh-pending.json").exists()
                    or any(j["state"] in ("queued", "running") for j in list_jobs(limit=100000))):
                return record("Pominięto wyłączenie z powodu trwającego zadania lub próby SSH.")
            if state.get("issue"):
                return record("Pominięto wyłączenie z powodu błędu ustawień zasilania.")
            if plan["wake"]["enabled"]:
                target = upcoming(plan["wake"], now)
                # A skipped local hour in spring must not leave the server off for a week.
                expected = min(((day - now.weekday()) * 1440 +
                               int(plan["wake"]["time"][:2]) * 60 + int(plan["wake"]["time"][3:]) -
                               now.hour * 60 - now.minute) % 10080 for day in plan["wake"]["days"])
                if (target != alarm() or state.get("alarm") != target or target - now.timestamp() < 240
                        or target - now.timestamp() > expected * 60 + 3700):
                    return record("Pominięto wyłączenie. Nie potwierdzono bezpiecznego terminu startu.")
            record("Zlecono planowe wyłączenie.")
            r.run(["systemctl", "--no-block", "poweroff"], timeout=10)
    except ConflictError:
        record("Pominięto wyłączenie. Wtyczka wykonuje inne zadanie.")
    except Exception:
        record("Nie udało się wykonać planowego wyłączenia.")
        raise


def tick(r, now=None):
    """No catch-up shutdown after boot, clock jumps or an interrupted job."""
    with operation_lock("system"):
        cfg, stat = paths()
        data, state = read_json(cfg, {}), read_json(stat, {})
        plan = validate(data.get("plan", defaults()))
        now = now or dt.datetime.now(timezone())
        previous = state.copy()
        errors = []
        try:
            state["alarm"] = program(upcoming(plan["wake"], now), state.get("alarm"))
        except (AppError, OSError, ValueError) as exc:
            errors.append(str(exc))
        if preferences := data.get("wol"):
            try:
                pending = set(preferences)
                for nic in adapters(r):
                    if nic["mac"] in pending:
                        apply_wol(r, nic, preferences[nic["mac"]])
                        pending.remove(nic["mac"])
                if pending:
                    errors.append("Brak zapisanej karty Ethernet.")
            except (AppError, OSError, ValueError) as exc:
                errors.append(str(exc))
        state["issue"] = " ".join(errors)
        if previous != state:
            atomic_write_json(stat, state)
        shutdown_if_due(r, plan, data, state, now)
    return {"issue": state["issue"]}


def uninstall():
    with operation_lock("system"):
        cfg, stat = paths()
        state = read_json(stat, {})
        program(None, state.get("alarm"))
        # No unattended poweroff may resume on a later reinstall.
        if cfg.exists():
            data = read_json(cfg)
            for row in data.get("plan", {}).values():
                row["enabled"] = False
            atomic_write_json(cfg, data)
        stat.unlink(missing_ok=True)
    return {"disabled": True}
