"""Structured error hierarchy for uniform JSON error reporting."""
from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base application error serialized to structured JSON."""

    def __init__(
        self,
        message: str,
        code: str = "INTERNAL_ERROR",
        details: dict[str, Any] | None = None,
        remediation: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details or {}
        self.remediation = remediation

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
        }
        if self.details:
            payload["details"] = self.details
        if self.remediation:
            payload["remediation"] = self.remediation
        return payload


class ValidationError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None, remediation: str | None = None) -> None:
        super().__init__(message, code="VALIDATION_ERROR", details=details, remediation=remediation)


class SecurityError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None, remediation: str | None = None) -> None:
        super().__init__(message, code="SECURITY_ERROR", details=details, remediation=remediation)


class MountGuardError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None, remediation: str | None = None) -> None:
        super().__init__(
            message,
            code="MOUNT_GUARD_FAILED",
            details=details,
            remediation=remediation
            or "Zamontuj właściwy dysk danych pod /srv/archive w zakładce Dyski i pamięć masowa.",
        )


class ConflictError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None, remediation: str | None = None) -> None:
        super().__init__(message, code="CONFLICT", details=details, remediation=remediation)


class NotFoundError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None, remediation: str | None = None) -> None:
        super().__init__(message, code="NOT_FOUND", details=details, remediation=remediation)


class CommandError(AppError):
    def __init__(
        self,
        message: str,
        returncode: int | None = None,
        stdout: str = "",
        stderr: str = "",
        remediation: str | None = None,
    ) -> None:
        super().__init__(
            message,
            code="COMMAND_FAILED",
            details={
                "returncode": returncode,
                "stdout": stdout[-4000:] if stdout else "",
                "stderr": stderr[-4000:] if stderr else "",
            },
            remediation=remediation,
        )
