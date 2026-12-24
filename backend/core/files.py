"""Atomic file operations, backup helpers, and safe .env quoting."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import shutil
import stat
import tempfile
import time
from typing import Any

from .errors import SecurityError, ValidationError


def ensure_dir(path: Path, mode: int = 0o700) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, mode)
    return path


def atomic_write_text(path: Path, content: str, *, mode: int = 0o600) -> None:
    """Atomically write text to a file, refusing to follow symlinks."""
    if path.is_symlink():
        raise SecurityError(f"Odmowa zapisu przez dowiązanie symboliczne: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.stat() if path.exists() else None
    fd, tmp_name = tempfile.mkstemp(prefix=".sm-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if existing is not None:
            os.chmod(tmp_name, mode if mode is not None else stat.S_IMODE(existing.st_mode))
        else:
            os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def atomic_write_json(path: Path, data: Any, *, mode: int = 0o600) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n", mode=mode)


def read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def backup_file(source: Path, backup_dir: Path, prefix: str = "") -> Path | None:
    """Create a timestamped backup copy of a configuration file before editing it."""
    if not source.exists():
        return None
    ensure_dir(backup_dir, mode=0o700)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = f"{prefix}{source.name}.{stamp}.bak"
    dest = backup_dir / name
    shutil.copy2(source, dest)
    os.chmod(dest, 0o600)
    return dest


def generate_secret(num_bytes: int = 24) -> str:
    """Generate a cryptographically secure hex secret (no shell/dotenv special chars)."""
    return secrets.token_hex(num_bytes)


def quote_dotenv_value(value: str) -> str:
    """Format a safe single-quoted .env value preventing $ and # interpolation."""
    if any(ch in value for ch in ("\r", "\n", "\0")):
        raise ValidationError("Wartość .env nie może zawierać znaków nowej linii ani NUL.")
    return "'" + value.replace("'", "\\'") + "'"


def parse_dotenv(text: str) -> dict[str, str]:
    """Parse a Compose .env file into a key-value dictionary."""
    result: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1].replace("\\'", "'")
        result[key] = val
    return result


def render_dotenv(entries: dict[str, str], header: str = "") -> str:
    lines: list[str] = []
    if header:
        for hline in header.splitlines():
            lines.append(f"# {hline}" if hline else "#")
    for key, val in entries.items():
        lines.append(f"{key}={quote_dotenv_value(str(val))}")
    return "\n".join(lines) + "\n"
