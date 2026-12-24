"""Security, input validation, command-injection, symlink, CSP, and static code audit tests."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tempfile
import unittest

from tests.helpers import PLUGIN_ROOT
from backend.core.errors import SecurityError, ValidationError
from backend.core.files import atomic_write_text
from backend.core.validation import (
    redact_secrets,
    validate_abs_path,
    validate_container_name,
    validate_device_path,
    validate_hostname,
    validate_label,
    validate_password,
    validate_port,
    validate_share_name,
    validate_username,
    validate_uuid,
)


INJECTION_PAYLOADS = [
    "; rm -rf /",
    "$(whoami)",
    "`id`",
    "foo | cat /etc/shadow",
    "foo\nbar",
    "foo\x00bar",
    "../etc/passwd",
]


class SecurityAndValidationTests(unittest.TestCase):
    def test_rejects_command_injection_across_all_validators(self) -> None:
        for payload in INJECTION_PAYLOADS:
            for fn in (
                validate_username,
                validate_share_name,
                validate_hostname,
                validate_device_path,
                validate_uuid,
                validate_label,
                validate_container_name,
            ):
                with self.assertRaises((ValidationError, SecurityError), msg=f"{fn.__name__} accepted {payload!r}"):
                    fn(payload)

    def test_rejects_dangerous_usernames_shares_paths_and_ports(self) -> None:
        with self.assertRaises(SecurityError):
            validate_username("root")
        with self.assertRaises(ValidationError):
            validate_share_name("global")
        with self.assertRaises(SecurityError):
            validate_abs_path("/srv/archive/../../etc/passwd")
        with self.assertRaises(SecurityError):
            validate_abs_path("/srv/archive/.server-manager/secrets", forbid_server_manager_meta=True)
        with self.assertRaises(ValidationError):
            validate_port(0)
        with self.assertRaises(ValidationError):
            validate_port(70000)
        with self.assertRaises(ValidationError):
            validate_port(True)
        with self.assertRaises(ValidationError):
            validate_password("short")
        with self.assertRaises(ValidationError):
            validate_password("validpass\ninjected")

    def test_atomic_write_refuses_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "real.txt"
            target.write_text("orig", encoding="utf-8")
            link = Path(td) / "link.txt"
            link.symlink_to(target)
            with self.assertRaises(SecurityError):
                atomic_write_text(link, "evil")
            self.assertEqual(target.read_text(encoding="utf-8"), "orig")

    def test_redact_secrets_masks_passwords_jwts_and_uris(self) -> None:
        raw = "DB_PASSWORD=MySuperSecret123 amqp://guest:rabbitpass@host:5672 ONLYOFFICE_JWT='tok999'"
        clean = redact_secrets(raw, extra_secrets=("MySuperSecret123",))
        self.assertNotIn("MySuperSecret123", clean)
        self.assertNotIn("rabbitpass", clean)
        self.assertNotIn("tok999", clean)
        self.assertIn("[REDACTED]", clean)

    def test_static_backend_audit_no_shell_eval_or_chmod_777(self) -> None:
        import ast
        backend_dir = PLUGIN_ROOT / "backend"
        for pyfile in backend_dir.rglob("*.py"):
            tree = ast.parse(pyfile.read_text(encoding="utf-8"), filename=str(pyfile))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Name) and node.func.id in ("eval", "exec"):
                        self.fail(f"{node.func.id}() call found in {pyfile}:{node.lineno}")
                    if isinstance(node.func, ast.Attribute) and node.func.attr == "system":
                        self.fail(f"os.system() call found in {pyfile}:{node.lineno}")
                    for kw in node.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            self.fail(f"shell=True found in {pyfile}:{node.lineno}")
                if isinstance(node, ast.Constant) and node.value == 0o777:
                    self.fail(f"0o777 constant found in {pyfile}:{node.lineno}")

    def test_static_frontend_csp_and_manifest_compliance(self) -> None:
        manifest = json.loads((PLUGIN_ROOT / "cockpit" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["tools"]["server-manager"]["label"], "Procesy")
        csp = manifest["content-security-policy"]
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertNotIn("unsafe-eval", csp)

        index_html = (PLUGIN_ROOT / "cockpit" / "index.html").read_text(encoding="utf-8")
        self.assertNotRegex(index_html, r"\bon[a-z]+\s*=", "Inline event handler found in index.html")
        self.assertNotRegex(index_html, r"https?://", "External CDN URL found in index.html")

        for jsfile in (PLUGIN_ROOT / "cockpit").rglob("*.js"):
            code = jsfile.read_text(encoding="utf-8")
            self.assertNotRegex(code, r"\beval\(", f"eval() found in {jsfile}")
            self.assertNotIn("innerHTML", code, f"innerHTML found in {jsfile}")


if __name__ == "__main__":
    unittest.main()
