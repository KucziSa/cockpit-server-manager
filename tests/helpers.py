"""Shared test fixtures and FakeCommandRunner for deterministic unit & security tests."""
from __future__ import annotations

from pathlib import Path
import sys
from typing import Callable, Iterable, Sequence

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

from backend.core.errors import CommandError
from backend.core.runner import CommandResult, CommandRunner


class FakeCommandRunner(CommandRunner):
    """Deterministic stub for CommandRunner recording all commands without touching the real OS."""

    def __init__(
        self,
        *,
        binaries: set[str] | None = None,
        handler: Callable[[tuple[str, ...], str | None], tuple[int, str, str]] | None = None,
    ) -> None:
        self.binaries = set(binaries or {"lsblk", "findmnt", "blkid", "mount", "umount", "systemctl", "docker", "nginx", "testparm", "pdbedit", "smbpasswd", "tailscale", "curl", "smartctl", "ss", "ip", "hostname", "tar", "useradd", "usermod", "gpasswd", "groupadd", "chgrp", "parted", "mkfs.ext4", "shutdown"})
        self.handler = handler
        self.calls: list[tuple[tuple[str, ...], str | None]] = []

    def which(self, binary: str) -> str | None:
        return f"/usr/bin/{binary}" if binary in self.binaries else None

    def stream(self, args, on_line, *, timeout=86400, cwd=None, ok_returncodes=(0,)) -> int:
        cmd = tuple(args)
        self.calls.append((cmd, None))
        rc, out, err = (self.handler(cmd, None) if self.handler else (0, "", ""))
        for line in (out or "").splitlines():
            on_line(line)
        if rc not in ok_returncodes:
            raise CommandError(f"Fake stream error for {cmd[0]}: {err}", returncode=rc)
        return rc

    def run(
        self,
        args: Sequence[str],
        *,
        cwd: str | Path | None = None,
        timeout: int = 60,
        input_text: str | None = None,
        check: bool = True,
        env: dict[str, str] | None = None,
        merge_stderr: bool = False,
        log: Callable[[str], None] | None = None,
        extra_secrets: Iterable[str] = (),
    ) -> CommandResult:
        cmd = tuple(args)
        self.calls.append((cmd, input_text))
        if self.handler is not None:
            rc, out, err = self.handler(cmd, input_text)
        else:
            rc, out, err = 0, "", ""
        if merge_stderr and err:
            out = (out + "\n" + err).strip()
            err = ""
        res = CommandResult(args=cmd, returncode=rc, stdout=out, stderr=err)
        if check and rc != 0:
            raise CommandError(f"Fake error for {cmd[0]}: {err or out}", returncode=rc, stdout=out, stderr=err)
        return res
