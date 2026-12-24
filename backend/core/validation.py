"""Strict input validation and secret redaction."""
from __future__ import annotations

import ipaddress
from pathlib import Path
import re
from typing import Iterable

from .errors import SecurityError, ValidationError

USERNAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
SHARE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
RESERVED_SHARES = {"global", "homes", "printers", "print$", "ipc$"}
HOSTNAME_RE = re.compile(r"^[a-zA-Z0-9](?:[a-zA-Z0-9.-]{0,251}[a-zA-Z0-9])?$")
UUID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{3,63}$")
DEVICE_PATH_RE = re.compile(r"^/dev/(?:sd[a-z]+[0-9]*|nvme[0-9]+n[0-9]+(?:p[0-9]+)?|vd[a-z]+[0-9]*|mmcblk[0-9]+(?:p[0-9]+)?|hd[a-z]+[0-9]*|md[0-9]+(?:p[0-9]+)?|loop[0-9]+(?:p[0-9]+)?|mapper/[A-Za-z0-9._-]+|disk/by-[a-z-]+/[A-Za-z0-9._:-]+)$")
LABEL_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")
UNIT_NAME_RE = re.compile(r"^[A-Za-z0-9@._-]{1,128}$")
CONTAINER_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
VERSION_TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
EMAIL_RE = re.compile(r"^[^\s@<>\"']+@[^\s@<>\"']+\.[^\s@<>\"']+$")
URL_PATH_RE = re.compile(r"^/[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]{0,256}$")
JOB_ID_RE = re.compile(r"^[a-f0-9]{32}$")

SENSITIVE_KEY_PATTERNS = (
    re.compile(r"(?i)((?:password|passwd|secret|token|jwt|api[_-]?key|private[_-]?key|pwd)\s*[:=]\s*)(['\"]?)([^'\"\s\r\n]+)\2"),
    re.compile(r"(?i)(amqp://[^:\s]+:)([^@\s]+)(@)"),
    re.compile(r"(?i)(postgres(?:ql)?://[^:\s]+:)([^@\s]+)(@)"),
)


def require_non_control_str(value: object, field: str, max_len: int = 256, min_len: int = 1) -> str:
    if not isinstance(value, str):
        raise ValidationError(f"Pole „{field}” musi być tekstem.")
    if len(value) < min_len or len(value) > max_len:
        raise ValidationError(f"Pole „{field}” musi mieć długość {min_len}–{max_len} znaków.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValidationError(f"Pole „{field}” zawiera niedozwolone znaki sterujące.")
    return value


def validate_username(username: object, *, allow_root: bool = False) -> str:
    value = require_non_control_str(username, "nazwa użytkownika", max_len=32)
    if not USERNAME_RE.fullmatch(value):
        raise ValidationError("Nieprawidłowa nazwa użytkownika Linux/Samba (dozwolone małe litery, cyfry, _ i -).")
    if value == "root" and not allow_root:
        raise SecurityError("Operacje na koncie root są zablokowane.")
    return value


def validate_password(password: object, field: str = "hasło", min_len: int = 6) -> str:
    if not isinstance(password, str):
        raise ValidationError(f"Pole „{field}” musi być tekstem.")
    if len(password) < min_len or len(password) > 1024:
        raise ValidationError(f"Pole „{field}” musi mieć od {min_len} do 1024 znaków.")
    if any(ch in password for ch in ("\r", "\n", "\0")):
        raise ValidationError(f"Pole „{field}” nie może zawierać znaków nowej linii ani NUL.")
    if password.endswith("\\"):
        raise ValidationError(f"Pole „{field}” nie może kończyć się ukośnikiem odwrotnym.")
    return password


def validate_port(port: object, field: str = "port") -> int:
    if isinstance(port, bool):
        raise ValidationError(f"Pole „{field}” musi być liczbą z zakresu 1–65535.")
    try:
        num = int(str(port).strip())
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"Pole „{field}” musi być liczbą całkowitą.") from exc
    if not 1 <= num <= 65535:
        raise ValidationError(f"Pole „{field}” musi być w zakresie 1–65535.")
    return num


def validate_hostname(host: object, field: str = "nazwa hosta") -> str:
    value = require_non_control_str(host, field, max_len=253).strip()
    if not HOSTNAME_RE.fullmatch(value):
        raise ValidationError(f"Nieprawidłowa {field}.")
    return value


def validate_ip_or_host(host: object, field: str = "adres docelowy") -> str:
    value = require_non_control_str(host, field, max_len=253).strip()
    try:
        ipaddress.ip_address(value)
        return value
    except ValueError:
        return validate_hostname(value, field)


def validate_abs_path(
    raw: object,
    field: str = "ścieżka",
    *,
    allow_root: bool = False,
    forbid_server_manager_meta: bool = False,
) -> Path:
    value = require_non_control_str(raw, field, max_len=512).strip()
    if not value.startswith("/"):
        raise ValidationError(f"Pole „{field}” musi być ścieżką bezwzględną.")
    parts = value.split("/")
    if ".." in parts:
        raise SecurityError(f"Ścieżka „{field}” nie może zawierać segmentu '..'.")
    if not allow_root and value.rstrip("/") == "":
        raise SecurityError("Katalog główny '/' jest niedozwolony dla tej operacji.")
    path = Path(value)
    if forbid_server_manager_meta and ".server-manager" in path.parts:
        raise SecurityError("Katalog techniczny .server-manager nie może być udostępniany ani modyfikowany przez ten moduł.")
    return path


def validate_device_path(raw: object) -> str:
    value = require_non_control_str(raw, "urządzenie blokowe", max_len=128).strip()
    if ".." in value or not DEVICE_PATH_RE.fullmatch(value):
        raise ValidationError("Nieprawidłowa ścieżka urządzenia blokowego (np. /dev/sdb1 lub /dev/nvme0n1p1).")
    return value


def validate_uuid(raw: object) -> str:
    value = require_non_control_str(raw, "UUID", max_len=64).strip()
    if not UUID_RE.fullmatch(value):
        raise ValidationError("Nieprawidłowy format UUID urządzenia.")
    return value


def validate_label(raw: object) -> str:
    value = require_non_control_str(raw, "etykieta", max_len=32).strip()
    if not LABEL_RE.fullmatch(value):
        raise ValidationError("Etykieta dysku może zawierać wyłącznie litery, cyfry, '.', '_' oraz '-'.")
    return value


def validate_share_name(raw: object) -> str:
    value = require_non_control_str(raw, "nazwa udziału", max_len=64).strip()
    if not SHARE_NAME_RE.fullmatch(value) or value.lower() in RESERVED_SHARES:
        raise ValidationError("Nieprawidłowa lub zarezerwowana nazwa udziału Samba.")
    return value


def validate_unit_name(raw: object) -> str:
    value = require_non_control_str(raw, "jednostka systemd", max_len=128).strip()
    if not UNIT_NAME_RE.fullmatch(value):
        raise ValidationError("Nieprawidłowa nazwa jednostki systemd.")
    return value


def validate_container_name(raw: object) -> str:
    value = require_non_control_str(raw, "nazwa kontenera", max_len=128).strip()
    if not CONTAINER_NAME_RE.fullmatch(value):
        raise ValidationError("Nieprawidłowa nazwa kontenera Docker.")
    return value


def validate_version_tag(raw: object, field: str = "wersja") -> str:
    value = require_non_control_str(raw, field, max_len=64).strip()
    if not VERSION_TAG_RE.fullmatch(value):
        raise ValidationError(f"Nieprawidłowy format pola „{field}”.")
    return value


def validate_email(raw: object) -> str:
    value = require_non_control_str(raw, "adres e-mail", max_len=254).strip()
    if not EMAIL_RE.fullmatch(value):
        raise ValidationError("Podaj prawidłowy adres e-mail.")
    return value


def validate_url_path(raw: object) -> str:
    value = require_non_control_str(raw, "ścieżka URL", max_len=256).strip()
    if not URL_PATH_RE.fullmatch(value) or ".." in value:
        raise ValidationError("Nieprawidłowa ścieżka URL.")
    return value


def validate_job_id(raw: object) -> str:
    value = require_non_control_str(raw, "ID zadania", max_len=32)
    if not JOB_ID_RE.fullmatch(value):
        raise ValidationError("Nieprawidłowy identyfikator zadania.")
    return value


def redact_secrets(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Redact credentials, passwords, JWTs and custom secrets before writing to logs."""
    if not text:
        return text
    redacted = text
    for secret in extra_secrets:
        if secret and len(secret) >= 4:
            redacted = redacted.replace(secret, "[REDACTED]")
    redacted = SENSITIVE_KEY_PATTERNS[0].sub(r"\1\2[REDACTED]\2", redacted)
    redacted = SENSITIVE_KEY_PATTERNS[1].sub(r"\1[REDACTED]\3", redacted)
    redacted = SENSITIVE_KEY_PATTERNS[2].sub(r"\1[REDACTED]\3", redacted)
    return redacted
