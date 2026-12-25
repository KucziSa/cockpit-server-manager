"""Persistent asynchronous job execution via systemd-run with flock isolation."""
from __future__ import annotations

import re
import os
from pathlib import Path
import time
from typing import Any, Callable
import uuid

from .config import get_state_dir
from .errors import AppError, ConflictError, NotFoundError
from .files import atomic_write_json, ensure_dir, read_json
from .locks import operation_lock
from .runner import CommandRunner
from .validation import redact_secrets, validate_job_id

STALE_JOB_SECONDS = 3600


def jobs_dir() -> Path:
    return ensure_dir(get_state_dir() / "jobs", mode=0o700)


def read_job(job_id: str, *, tail_bytes: int = 100_000) -> dict[str, Any]:
    jid = validate_job_id(job_id)
    jdir = jobs_dir()
    meta_path = jdir / f"{jid}.json"
    if not meta_path.is_file():
        raise NotFoundError(f"Nie znaleziono zadania {jid}.")
    data = read_json(meta_path)
    log_path = jdir / f"{jid}.log"
    if log_path.is_file():
        with log_path.open("rb") as stream:
            size = log_path.stat().st_size
            stream.seek(max(0, size - tail_bytes))
            data["log"] = stream.read().decode("utf-8", errors="replace")
    else:
        data["log"] = ""
    if data.get("state") in ("queued", "running"):
        updated = float(data.get("updated_at_ts", 0))
        if updated and time.time() - updated > (86400 if data.get("group") == "backup" or data.get("action","").startswith("migrate-") else STALE_JOB_SECONDS):
            data["state"] = "error"
            data["message"] = "Zadanie przekroczyło limit czasu lub zostało przerwane. Sprawdź dziennik systemd."
    return data


def list_jobs(limit: int = 30) -> list[dict[str, Any]]:
    jdir = jobs_dir()
    items: list[dict[str, Any]] = []
    for path in jdir.glob("*.json"):
        if len(path.stem) != 32:
            continue
        data = read_json(path)
        if isinstance(data, dict):
            if data.get("state") in ("queued", "running"):
                data = read_job(path.stem, tail_bytes=0)
            items.append(data)
    items.sort(key=lambda item: float(item.get("created_at_ts", 0)), reverse=True)
    return items[:limit]


class JobReporter:
    """Progress and redacted log writer for a running job."""

    def __init__(self, job_id: str, extra_secrets: tuple[str, ...] = ()) -> None:
        self.job_id = validate_job_id(job_id)
        self.extra_secrets = extra_secrets
        self.jdir = jobs_dir()
        self.meta_path = self.jdir / f"{self.job_id}.json"
        self.log_path = self.jdir / f"{self.job_id}.log"
        self.payload_path = self.jdir / f"{self.job_id}.payload.json"
        self.data: dict[str, Any] = read_json(self.meta_path) or {}

    def log(self, message: str, *, percent: int | None = None, step: str | None = None) -> None:
        clean = redact_secrets(str(message), self.extra_secrets)
        stamp = time.strftime("%H:%M:%S")
        with self.log_path.open("a", encoding="utf-8") as stream:
            stream.write(f"[{stamp}] {clean}\n")
        os.chmod(self.log_path, 0o600)
        self.data["message"] = clean[:500]
        phase = re.match(r"^(\d+)/(\d+)\s", clean)
        if phase and percent is None and int(phase[2]):
            percent = max(self.data.get("percent",0), min(98, int(phase[1]) * 100 // int(phase[2])))
            step = clean
        if percent is not None:
            self.data["percent"] = max(0, min(100, int(percent)))
        if step is not None:
            self.data["step"] = step
        self.data["updated_at_ts"] = time.time()
        self.data["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        atomic_write_json(self.meta_path, self.data, mode=0o600)

    def finish(self, result: Any = None) -> None:
        self.data["state"] = "done"
        self.data["percent"] = 100
        self.data["result"] = result
        self.data["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.log("Operacja zakończona pomyślnie.")
        self._cleanup_payload()

    def fail(self, error: Exception) -> None:
        self.data["state"] = "error"
        self.data["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        if isinstance(error, AppError):
            self.data["error"] = {"code": error.code, "message": redact_secrets(error.message, self.extra_secrets)}
            self.log(f"BŁĄD [{error.code}]: {error.message}")
        else:
            self.data["error"] = {"code": "JOB_FAILED", "message": redact_secrets(str(error), self.extra_secrets)}
            self.log(f"BŁĄD: {error}")
        self._cleanup_payload()

    def _cleanup_payload(self) -> None:
        # Remove temporary sensitive input payloads once the job completes or fails.
        if self.payload_path.exists():
            try:
                self.payload_path.unlink()
            except OSError:
                pass


def submit_job(
    runner: CommandRunner,
    *,
    group: str,
    module: str,
    action: str,
    payload: dict[str, Any] | None = None,
    cli_path: str | Path | None = None,
    inline_executor: Callable[[JobReporter, dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Queue a persistent background job using systemd-run (or inline in test mode)."""
    jdir = jobs_dir()
    job_id = uuid.uuid4().hex
    now_ts = time.time()
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    meta = {
        "job_id": job_id,
        "group": group,
        "module": module,
        "action": action,
        "state": "queued",
        "percent": 0,
        "step": "Oczekiwanie na uruchomienie",
        "message": "Zadanie zostało zakolejkowane…",
        "created_at": now_iso,
        "created_at_ts": now_ts,
        "updated_at": now_iso,
        "updated_at_ts": now_ts,
        "result": None,
        "error": None,
    }
    unit_name = f"server-manager-job-{group}"

    with operation_lock(group):
        if inline_executor is None:
            active_res = runner.run(
                ["systemctl", "show", f"{unit_name}.service", "--property=ActiveState", "--value"],
                timeout=15,
                check=False,
            )
            if active_res.returncode == 0 and active_res.stdout.strip() in (
                "active",
                "activating",
                "deactivating",
                "reloading",
            ):
                raise ConflictError(f"Zadanie w grupie „{group}” już działa w systemd ({unit_name}).")

        atomic_write_json(jdir / f"{job_id}.json", meta, mode=0o600)
        if payload:
            atomic_write_json(jdir / f"{job_id}.payload.json", payload, mode=0o600)
        (jdir / f"{group}.latest").write_text(job_id, encoding="utf-8")

        if inline_executor is not None:
            reporter = JobReporter(job_id)
            reporter.data["state"] = "running"
            reporter.log(f"Uruchamianie zadania {module}.{action}…", percent=5)
            try:
                result = inline_executor(reporter, payload or {})
                reporter.finish(result)
            except Exception as exc:
                reporter.fail(exc)
            return read_job(job_id)

        script = str(cli_path or (Path(__file__).resolve().parents[1] / "cli.py"))
        try:
            runner.run(
                [
                    "systemd-run",
                    "--quiet",
                    "--collect",
                    f"--unit={unit_name}",
                    "--property=Type=exec",
                    "--property=RuntimeMaxSec=86400" if group == "backup" or action.startswith("migrate-") else "--property=RuntimeMaxSec=3600",
                    "/usr/bin/python3",
                    script,
                    "jobs",
                    "worker",
                    job_id,
                ],
                timeout=30,
            )
        except Exception as exc:
            reporter = JobReporter(job_id)
            reporter.fail(exc)
            raise
    return {"job_id": job_id, "state": "queued", "group": group, "module": module, "action": action}


def run_worker(
    job_id: str,
    executor: Callable[[str, str, JobReporter, dict[str, Any]], Any],
) -> dict[str, Any]:
    """Execute a previously queued job under an exclusive group lock."""
    meta = read_job(job_id)
    group = meta["group"]
    payload_path = jobs_dir() / f"{job_id}.payload.json"
    payload = read_json(payload_path, default={}) or {}
    extra_secrets = tuple(
        str(v)
        for k, v in payload.items()
        if isinstance(v, str)
        and any(word in k.lower() for word in ("pass", "secret", "jwt", "token", "key"))
        and len(v) >= 4
    )
    overrides = payload.get("secrets_override")
    if isinstance(overrides, dict):
        extra_secrets += tuple(v for v in overrides.values() if isinstance(v, str) and v)
    with operation_lock(group, blocking=True):
        if read_job(job_id)["state"] != "queued":
            raise ConflictError("Zadanie zostało już uruchomione.")
        # The worker now owns the input in memory. A force-killed task must leave no password file.
        payload_path.unlink(missing_ok=True)
        reporter = JobReporter(job_id, extra_secrets=extra_secrets)
        reporter.data["state"] = "running"
        reporter.log(f"Rozpoczęto zadanie {meta['module']}.{meta['action']}.", percent=5)
        try:
            result = executor(meta["module"], meta["action"], reporter, payload)
            reporter.finish(result)
        except Exception as exc:
            reporter.fail(exc)
    return read_job(job_id)
