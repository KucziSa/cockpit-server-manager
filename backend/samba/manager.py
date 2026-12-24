"""Samba native service, real role-based users, and safe share management."""
from __future__ import annotations

import grp
import os
from pathlib import Path
import pwd
import re
from typing import Any, Callable

from ..core.config import get_backup_dir, load_config, save_config, sync_portable_manifest
from ..core.errors import AppError, ConflictError, SecurityError, ValidationError
from ..core.files import atomic_write_text, backup_file
from ..core.locks import operation_lock
from ..core.runner import CommandRunner
from ..storage.guard import verify_mount_guard
from ..core.validation import validate_abs_path, validate_password, validate_share_name, validate_username

ROLE_GROUPS = {
    "share_admin": "smb-admins",
    "rw": "smb-rw",
    "ro": "smb-ro",
    "custom": "smb-users",
}
ALL_SMB_GROUPS = ("smb-admins", "smb-rw", "smb-ro", "smb-users")
MANAGED_SHARES_CONF = Path("/etc/samba/server-manager-shares.conf")
MAIN_SMB_CONF = Path("/etc/samba/smb.conf")


def detect_default_samba_path(username: str | None = None) -> dict[str, Any]:
    """Detect XDG Desktop/Pulpit directory without hardcoding username or locale."""
    account = None
    if username:
        try:
            account = pwd.getpwnam(validate_username(username))
        except KeyError:
            account = None
    if account is None:
        # Pick first regular human user (UID >= 1000, not nobody)
        candidates = [u for u in pwd.getpwall() if 1000 <= u.pw_uid < 60000 and Path(u.pw_dir).is_dir()]
        if candidates:
            account = sorted(candidates, key=lambda u: u.pw_uid)[0]

    if account is None:
        return {"user": "", "desktop_dir": "/srv/samba", "suggested_path": "/srv/samba/share", "has_desktop": False}

    home = Path(account.pw_dir)
    xdg = home / ".config" / "user-dirs.dirs"
    desktop: Path | None = None
    if xdg.is_file():
        m = re.search(r'^XDG_DESKTOP_DIR="([^"\n]+)"$', xdg.read_text(encoding="utf-8", errors="replace"), re.M)
        if m:
            raw = m.group(1).replace("${HOME}", str(home)).replace("$HOME", str(home))
            if "$" not in raw and "`" not in raw:
                desktop = Path(raw)
    if desktop is None:
        if (home / "Pulpit").is_dir():
            desktop = home / "Pulpit"
        elif (home / "Desktop").is_dir():
            desktop = home / "Desktop"
        else:
            desktop = home / "Pulpit"

    return {
        "user": account.pw_name,
        "home": str(home),
        "desktop_dir": str(desktop),
        "suggested_path": str(desktop / "samba"),
        "has_desktop": desktop.is_dir(),
    }


def _ensure_samba_groups(runner: CommandRunner) -> None:
    for g in ALL_SMB_GROUPS:
        runner.run(["groupadd", "-f", g], timeout=15, check=False)


def _get_service_status(runner: CommandRunner) -> dict[str, Any]:
    installed = bool(runner.which("smbd") and runner.which("smbpasswd"))
    res = runner.run(
        ["systemctl", "show", "smbd.service", "--property=LoadState,ActiveState,SubState,UnitFileState"],
        timeout=15,
        check=False,
    )
    props = dict(line.split("=", 1) for line in res.stdout.splitlines() if "=" in line)
    return {
        "installed": installed,
        "loaded": props.get("LoadState") == "loaded",
        "running": props.get("ActiveState") == "active",
        "active_state": props.get("ActiveState", "inactive"),
        "sub_state": props.get("SubState", "dead"),
        "autostart": props.get("UnitFileState") == "enabled",
    }


def parse_smb_conf_sections(text: str) -> list[dict[str, Any]]:
    """Parse smb.conf into share sections without altering comments or unmanaged entries."""
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1].strip()
            current = {"name": name, "params": {}}
            sections.append(current)
        elif current is not None and "=" in line:
            k, v = line.split("=", 1)
            current["params"][k.strip().lower()] = v.strip()
    return sections


def list_samba_users(runner: CommandRunner) -> list[dict[str, Any]]:
    """Return full Samba user table with status, role, groups, shares, and RO/RW access."""
    cfg = load_config()
    saved_roles = cfg["samba"].get("user_roles", {})
    managed_shares = cfg["samba"].get("managed_shares", [])

    res = runner.run(["pdbedit", "-L", "-v"], timeout=20, check=False)
    if res.returncode != 0:
        # Fallback to short list
        short = runner.run(["pdbedit", "-L"], timeout=15, check=False)
        if short.returncode != 0:
            return []
        usernames = [line.split(":", 1)[0] for line in short.stdout.splitlines() if ":" in line]
        parsed_flags = {u: "" for u in usernames}
    else:
        parsed_flags = {}
        cur_user = ""
        for line in res.stdout.splitlines():
            if line.startswith("Unix username:"):
                cur_user = line.split(":", 1)[1].strip()
                parsed_flags[cur_user] = ""
            elif cur_user and line.startswith("Account Flags:"):
                parsed_flags[cur_user] = line.split(":", 1)[1].strip()

    users: list[dict[str, Any]] = []
    for username, flags in sorted(parsed_flags.items()):
        groups: list[str] = []
        for gname in ALL_SMB_GROUPS:
            try:
                if username in grp.getgrnam(gname).gr_mem:
                    groups.append(gname)
            except KeyError:
                pass
        role = saved_roles.get(username)
        if not role:
            if "smb-admins" in groups:
                role = "share_admin"
            elif "smb-rw" in groups:
                role = "rw"
            elif "smb-ro" in groups:
                role = "ro"
            else:
                role = "custom"

        accessible: list[dict[str, str]] = []
        for sh in managed_shares:
            if not sh.get("enabled", True):
                continue
            if role == "share_admin" or username in sh.get("write_users", []) or role == "rw":
                accessible.append({"share": sh["name"], "access": "rw"})
            elif username in sh.get("read_users", []) or role == "ro":
                accessible.append({"share": sh["name"], "access": "ro"})

        disabled = "D" in flags
        users.append(
            {
                "username": username,
                "enabled": not disabled,
                "status": "Zablokowany" if disabled else "Aktywny",
                "role": role,
                "groups": groups,
                "shares": accessible,
                "default_access": "rw" if role in ("share_admin", "rw") else ("ro" if role == "ro" else "custom"),
            }
        )
    return users


def list_samba_shares(
    runner: CommandRunner,
    *,
    main_conf: Path = MAIN_SMB_CONF,
    managed_conf: Path = MANAGED_SHARES_CONF,
) -> list[dict[str, Any]]:
    cfg = load_config()
    hostname = runner.run(["hostname"], timeout=5, check=False).stdout.strip() or "server"
    managed_list = cfg["samba"].get("managed_shares", [])
    managed_names = {s["name"] for s in managed_list}
    shares: list[dict[str, Any]] = []

    for s in managed_list:
        shares.append(
            {
                **s,
                "managed": True,
                "smb_url": f"smb://{hostname}.local/{s['name']}",
            }
        )

    # Also detect unmanaged shares in /etc/samba/smb.conf (read-only display, never overwritten!)
    if main_conf.is_file():
        for sec in parse_smb_conf_sections(main_conf.read_text(encoding="utf-8", errors="replace")):
            sname = sec["name"]
            if sname.lower() in ("global", "homes", "printers", "print$") or sname in managed_names:
                continue
            shares.append(
                {
                    "name": sname,
                    "path": sec["params"].get("path", ""),
                    "browseable": sec["params"].get("browseable", "yes").lower() == "yes",
                    "read_only": sec["params"].get("read only", "yes").lower() == "yes",
                    "enabled": True,
                    "managed": False,
                    "smb_url": f"smb://{hostname}.local/{sname}",
                }
            )
    return shares


def get_samba_status(runner: CommandRunner) -> dict[str, Any]:
    svc = _get_service_status(runner)
    return {
        "service": svc,
        "users": list_samba_users(runner) if svc["installed"] else [],
        "shares": list_samba_shares(runner),
        "default_location": detect_default_samba_path(),
    }


def install_samba(runner: CommandRunner, *, log: Callable[[str], None] | None = None) -> dict[str, Any]:
    with operation_lock("apt"):
        runner.run(["apt-get", "-o", "DPkg::Lock::Timeout=60", "update"], timeout=300, log=log)
        runner.run(
            ["apt-get", "-o", "DPkg::Lock::Timeout=60", "install", "-y", "samba", "samba-common-bin"],
            timeout=300,
            log=log,
        )
        _ensure_samba_groups(runner)
        runner.run(["systemctl", "start", "smbd.service"], timeout=60, log=log)
    return get_samba_status(runner)


def control_samba(runner: CommandRunner, action: str) -> dict[str, Any]:
    if action not in ("start", "stop", "restart", "autostart-on", "autostart-off"):
        raise ValidationError(f"Nieznana akcja Samba: {action}")
    with operation_lock("samba"):
        if action == "autostart-on":
            runner.run(["systemctl", "enable", "smbd.service"], timeout=20)
        elif action == "autostart-off":
            runner.run(["systemctl", "disable", "smbd.service"], timeout=20)
        else:
            runner.run(["systemctl", action, "smbd.service"], timeout=60)
    return get_samba_status(runner)


def manage_samba_user(
    runner: CommandRunner,
    operation: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """
    Add, edit role/groups, change password, lock/unlock, or remove a Samba user.
    - Share admin role NEVER adds user to sudo.
    - Removing a Samba user NEVER deletes the Linux user or home directory by default.
    - Passwords are passed strictly on stdin.
    """
    username = validate_username(payload.get("username", ""))
    if operation not in ("add", "edit", "password", "lock", "unlock", "remove"):
        raise ValidationError(f"Nieznana operacja użytkownika Samba: {operation}")

    try:
        account = pwd.getpwnam(username)
        if account.pw_uid < 1000:
            raise SecurityError("Nie można modyfikować kont systemowych (UID < 1000).")
    except KeyError:
        account = None

    with operation_lock("samba"):
        _ensure_samba_groups(runner)
        cfg = load_config()

        if operation == "remove":
            runner.run(["smbpasswd", "-x", username], timeout=20)
            for gname in ALL_SMB_GROUPS:
                runner.run(["gpasswd", "-d", username, gname], timeout=15, check=False)
            cfg["samba"]["user_roles"].pop(username, None)
            save_config(cfg)
            return {
                "removed": True,
                "username": username,
                "linux_account_preserved": True,
                "message": f"Usunięto konto Samba „{username}”. Konto systemowe Linux oraz katalog domowy zostały zachowane.",
            }

        if operation == "lock":
            runner.run(["smbpasswd", "-d", username], timeout=20)
            return {"locked": True, "username": username}

        if operation == "unlock":
            runner.run(["smbpasswd", "-e", username], timeout=20)
            return {"unlocked": True, "username": username}

        if operation == "password":
            password = validate_password(payload.get("password", ""), "hasło Samba", min_len=6)
            runner.run(
                ["smbpasswd", "-s", username],
                input_text=f"{password}\n{password}\n",
                timeout=20,
                extra_secrets=(password,),
            )
            return {"updated_password": True, "username": username}

        role = str(payload.get("role") or "rw")
        if role not in ROLE_GROUPS:
            raise ValidationError("Rola musi być jedną z: share_admin, rw, ro, custom.")

        if operation == "add":
            password = validate_password(payload.get("password", ""), "hasło Samba", min_len=6)
            if account is None:
                runner.run(["useradd", "-M", "-s", "/usr/sbin/nologin", username], timeout=20)
            # Assign role group (strictly never sudo!)
            for gname in ALL_SMB_GROUPS:
                runner.run(["gpasswd", "-d", username, gname], timeout=15, check=False)
            runner.run(["usermod", "-aG", ROLE_GROUPS[role], username], timeout=20)
            runner.run(
                ["smbpasswd", "-s", "-a", username],
                input_text=f"{password}\n{password}\n",
                timeout=20,
                extra_secrets=(password,),
            )
        elif operation == "edit":
            for gname in ALL_SMB_GROUPS:
                runner.run(["gpasswd", "-d", username, gname], timeout=15, check=False)
            runner.run(["usermod", "-aG", ROLE_GROUPS[role], username], timeout=20)

        cfg["samba"]["user_roles"][username] = role
        save_config(cfg)
        return {"ok": True, "username": username, "role": role, "group": ROLE_GROUPS[role]}


def render_managed_shares_conf(shares: list[dict[str, Any]]) -> str:
    """Render managed Samba shares to /etc/samba/server-manager-shares.conf (never chmod 777)."""
    lines = ["# Managed by server-manager (Procesy) — nie edytuj ręcznie"]
    for sh in shares:
        if not sh.get("enabled", True):
            continue
        valid_tokens = ["@smb-admins"]
        write_tokens = ["@smb-admins"]
        read_tokens: list[str] = []

        if not sh.get("read_only", False):
            valid_tokens.append("@smb-rw")
            write_tokens.append("@smb-rw")
        valid_tokens.append("@smb-ro")
        read_tokens.append("@smb-ro")

        for u in sh.get("write_users", []):
            valid_tokens.append(u)
            write_tokens.append(u)
        for u in sh.get("read_users", []):
            valid_tokens.append(u)
            read_tokens.append(u)

        lines.extend(
            [
                "",
                f"[{sh['name']}]",
                f"   path = {sh['path']}",
                f"   browseable = {'yes' if sh.get('browseable', True) else 'no'}",
                f"   read only = {'yes' if sh.get('read_only', False) else 'no'}",
                "   guest ok = no",
                f"   valid users = {' '.join(sorted(set(valid_tokens)))}",
                f"   write list = {' '.join(sorted(set(write_tokens)))}",
                f"   read list = {' '.join(sorted(set(read_tokens)))}",
                "   admin users = @smb-admins",
                "   create mask = 0660",
                "   directory mask = 2770",
                "   force group = smb-rw",
            ]
        )
    return "\n".join(lines) + "\n"


def _ensure_include_in_smb_conf(main_conf: Path, managed_conf: Path) -> Path | None:
    """Safely inject `include = /etc/samba/server-manager-shares.conf` in [global] with backup."""
    include_line = f"include = {managed_conf}"
    backup = backup_file(main_conf, get_backup_dir() / "samba", prefix="smb-")
    text = main_conf.read_text(encoding="utf-8", errors="replace") if main_conf.is_file() else "[global]\n   workgroup = WORKGROUP\n"
    if include_line in text:
        return backup
    if "[global]" in text:
        updated = text.replace("[global]", f"[global]\n   {include_line}", 1)
    else:
        updated = f"[global]\n   {include_line}\n\n" + text
    atomic_write_text(main_conf, updated, mode=0o644)
    return backup


def save_samba_share(
    runner: CommandRunner,
    share_data: dict[str, Any],
    *,
    main_conf: Path = MAIN_SMB_CONF,
    managed_conf: Path = MANAGED_SHARES_CONF,
) -> dict[str, Any]:
    """Create or update a managed Samba share, validate with testparm -s, and reload smbd."""
    name = validate_share_name(share_data.get("name", ""))
    # Forbids exposing .server-manager technical metadata directory!
    path = validate_abs_path(share_data.get("path", ""), "ścieżka udziału", forbid_server_manager_meta=True)
    write_users = [validate_username(u) for u in (share_data.get("write_users") or [])]
    read_users = [validate_username(u) for u in (share_data.get("read_users") or [])]

    with operation_lock("samba"), operation_lock("storage"):
        cfg = load_config()
        mp = Path(cfg["storage"]["mount_point"])
        if any(part.is_symlink() for part in (path, *path.parents)) or path in (mp, *mp.parents):
            raise SecurityError("Wybierz osobny katalog udziału bez dowiązań.")
        if path.is_relative_to(mp):
            verify_mount_guard(runner)
            if path.relative_to(mp).parts[0] in ("immich", "seafile", ".server-manager"):
                raise SecurityError("Użyj oddzielnego katalogu poza bazami i danymi aplikacji.")
        _ensure_samba_groups(runner)
        shares = [s for s in cfg["samba"].get("managed_shares", []) if s["name"] != name]
        entry = {
            "name": name,
            "path": str(path),
            "browseable": bool(share_data.get("browseable", True)),
            "read_only": bool(share_data.get("read_only", False)),
            "enabled": bool(share_data.get("enabled", True)),
            "write_users": sorted(set(write_users)),
            "read_users": sorted(set(read_users)),
        }
        shares.append(entry)

        # Create directory with group-writable sticky/setgid 2770 (NEVER 777!)
        if not path.exists():
            path.mkdir(parents=True, mode=0o700)
            runner.run(["chgrp", "smb-rw", str(path)], timeout=15)
            os.chmod(path, 0o2770)
        elif not path.is_dir():
            raise ValidationError("Ścieżka udziału musi być katalogiem.")

        prev_managed = managed_conf.read_text(encoding="utf-8") if managed_conf.is_file() else None
        main_backup = _ensure_include_in_smb_conf(main_conf, managed_conf)
        atomic_write_text(managed_conf, render_managed_shares_conf(shares), mode=0o644)

        test = runner.run(["testparm", "-s", str(main_conf)], timeout=20, check=False)
        if test.returncode != 0:
            # Rollback on testparm failure
            if prev_managed is not None:
                atomic_write_text(managed_conf, prev_managed, mode=0o644)
            elif managed_conf.is_file():
                managed_conf.unlink()
            if main_backup and main_backup.is_file():
                atomic_write_text(main_conf, main_backup.read_text(encoding="utf-8"), mode=0o644)
            raise AppError(
                f"Walidacja testparm nie powiodła się (przywrócono poprzednią konfigurację): {test.stderr.strip() or test.stdout.strip()}",
                code="SAMBA_CONFIG_ERROR",
            )

        runner.run(["systemctl", "reload-or-restart", "smbd.service"], timeout=30, check=False)
        cfg["samba"]["managed_shares"] = shares
        save_config(cfg)
        return {"saved": True, "share": entry}


def delete_samba_share(
    runner: CommandRunner,
    name: str,
    *,
    main_conf: Path = MAIN_SMB_CONF,
    managed_conf: Path = MANAGED_SHARES_CONF,
) -> dict[str, Any]:
    sname = validate_share_name(name)
    with operation_lock("samba"):
        cfg = load_config()
        old = cfg["samba"].get("managed_shares", [])
        remaining = [s for s in old if s["name"] != sname]
        if len(remaining) == len(old):
            raise AppError(f"Nie znaleziono zarządzanego udziału „{sname}”. Niezarządzane udziały są chronione.", code="NOT_FOUND")
        atomic_write_text(managed_conf, render_managed_shares_conf(remaining), mode=0o644)
        runner.run(["testparm", "-s", str(main_conf)], timeout=20, check=False)
        runner.run(["systemctl", "reload-or-restart", "smbd.service"], timeout=30, check=False)
        cfg["samba"]["managed_shares"] = remaining
        save_config(cfg)
        return {"deleted": True, "name": sname, "files_preserved": True}
