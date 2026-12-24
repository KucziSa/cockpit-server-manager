"""Safe subprocess execution layer (no shell evaluation, full timeout & testability)."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import subprocess
from typing import Callable, Iterable, Sequence

from .errors import CommandError
from .validation import redact_secrets


@dataclass(frozen=True)
class CommandResult:
    args: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str


class CommandRunner:
    """Executes OS commands safely via argv list (never shell=True)."""

    def which(self, binary: str) -> str | None:
        return shutil.which(binary)

    def stream(
        self,
        args: Sequence[str],
        on_line: Callable[[str], None],
        *,
        timeout: int = 86400,
        cwd: str | Path | None = None,
        ok_returncodes: Sequence[int] = (0,),
    ) -> int:
        """Run a long command line-by-line (rsync progress etc.) without buffering all output."""
        if not args or not all(isinstance(a, str) for a in args):
            raise ValueError("args must be a non-empty sequence of strings")
        env = {**os.environ, "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "DEBIAN_FRONTEND":"noninteractive", "COMPOSE_ANSI":"never"}
        try:
            proc = subprocess.Popen(
                list(args),
                cwd=str(cwd) if cwd is not None else None,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=env,
                shell=False,
            )
        except FileNotFoundError as exc:
            raise CommandError(f"Nie znaleziono polecenia systemowego: {args[0]}", returncode=127) from exc
        import threading

        timer = threading.Timer(timeout, proc.kill)
        timer.start()
        try:
            assert proc.stdout is not None
            # rsync progress uses \r; split on both separators.
            buffer = ""
            while True:
                chunk = proc.stdout.read(1)
                if not chunk:
                    break
                if chunk in ("\n", "\r"):
                    if buffer.strip():
                        on_line(buffer.strip())
                    buffer = ""
                else:
                    buffer += chunk
            if buffer.strip():
                on_line(buffer.strip())
            code = proc.wait()
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if proc.stdout:
                proc.stdout.close()
        if code not in ok_returncodes:
            raise CommandError(f"Polecenie {args[0]} zakończyło się błędem (kod {code}).", returncode=code)
        return code

    def dump(self, args: Sequence[str], path: Path, *, timeout: int = 1800) -> None:
        """Stream binary stdout directly to a private file, never into logs or RAM."""
        with path.open("xb") as out:
            os.fchmod(out.fileno(), 0o600)
            try:
                result = subprocess.run(list(args), stdout=out, stderr=subprocess.DEVNULL,
                                        stdin=subprocess.DEVNULL, timeout=timeout)
                if result.returncode or not out.tell():
                    raise CommandError(f"Nie udało się utworzyć zrzutu {path.name}.", returncode=result.returncode)
                out.flush()
                os.fsync(out.fileno())
            except BaseException:
                path.unlink(missing_ok=True)
                raise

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
        if not args or not all(isinstance(a, str) for a in args):
            raise ValueError("args must be a non-empty sequence of strings")
        if log:
            log("$ " + redact_secrets(" ".join(args), extra_secrets))
        # Forward long package and Compose jobs while they run, without buffering entire output.
        package_job = args[0] == "apt-get" and "-s" not in args and "--simulate" not in args
        compose_job = args[:2] == ["docker", "compose"] and ("pull" in args or "up" in args)
        if log and check and not env and input_text is None and (package_job or compose_job):
            self.stream(args, lambda line: log(redact_secrets(line, extra_secrets)), timeout=timeout, cwd=cwd)
            return CommandResult(tuple(args), 0, "", "")
        merged_env = {
            **os.environ,
            "LC_ALL": "C.UTF-8",
            "LANG": "C.UTF-8",
            "COMPOSE_ANSI": "never",
            "DEBIAN_FRONTEND": "noninteractive",
        }
        if env:
            merged_env.update(env)
        try:
            proc = subprocess.run(
                list(args),
                cwd=str(cwd) if cwd is not None else None,
                input=input_text,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT if merge_stderr else subprocess.PIPE,
                timeout=timeout,
                env=merged_env,
                shell=False,
            )
        except FileNotFoundError as exc:
            raise CommandError(
                f"Nie znaleziono polecenia systemowego: {args[0]}",
                returncode=127,
                remediation=f"Zainstaluj brakujący pakiet dostarczający polecenie {args[0]}.",
            ) from exc
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            if log:
                if out:
                    log("[stdout] " + redact_secrets(out.rstrip(), extra_secrets))
                if err:
                    log("[stderr] " + redact_secrets(err.rstrip(), extra_secrets))
            raise CommandError(
                f"Przekroczono limit czasu ({timeout}s) dla polecenia {args[0]}.",
                returncode=124,
                stdout=redact_secrets(out, extra_secrets),
                stderr=redact_secrets(err, extra_secrets),
                remediation="Sprawdź aktualny stan usługi i logi — operacja mogła się wykonać częściowo.",
            ) from exc

        stdout = proc.stdout or ""
        stderr = "" if merge_stderr else (proc.stderr or "")
        if log:
            if stdout.strip():
                log("[stdout] " + redact_secrets(stdout.rstrip(), extra_secrets))
            if stderr.strip():
                log("[stderr] " + redact_secrets(stderr.rstrip(), extra_secrets))

        res = CommandResult(args=tuple(args), returncode=proc.returncode, stdout=stdout, stderr=stderr)
        if check and proc.returncode != 0:
            if args[:2] == ["docker", "compose"] and "config" in args:
                raise CommandError("Docker Compose odrzucił konfigurację. Sprawdź składnię YAML i wartości w .env.",
                                   returncode=proc.returncode)
            detail = redact_secrets((stderr or stdout).strip(), extra_secrets)
            raise CommandError(
                f"Polecenie {args[0]} zakończyło się błędem (kod {proc.returncode}): {detail[:500]}",
                returncode=proc.returncode,
                stdout=redact_secrets(stdout, extra_secrets),
                stderr=redact_secrets(stderr, extra_secrets),
            )
        return res
