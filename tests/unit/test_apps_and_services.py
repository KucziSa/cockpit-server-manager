"""Unit tests for independent autostart, apps, Seafile/OnlyOffice, Samba, Tailscale, nginx, system, and backup."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest

from tests.helpers import FakeCommandRunner
from backend.apps.manager import control_app, set_app_autostart, uninstall_app
from backend.backup.manager import export_configuration, import_configuration, run_streaming_backup
from backend.core.config import default_config, save_config
from backend.core.errors import AppError, ConflictError, MountGuardError, SecurityError, ValidationError
from backend.nginx.manager import render_dashboard_html, save_dashboard_config
from backend.samba.manager import manage_samba_user, render_managed_shares_conf, save_samba_share
from backend.seafile.manager import _check_editor_page, diagnose_onlyoffice_integration, render_seafile_nginx_conf, update_seahub_settings
from backend.system.manager import set_boot_mode, set_power_button_config, system_power_action
from backend.tailscale.manager import control_tailscale, get_tailscale_status, save_serve_service


class AppsAndServicesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        os.environ["SERVER_MANAGER_CONFIG_DIR"] = str(self.root / "etc")
        os.environ["SERVER_MANAGER_STATE_DIR"] = str(self.root / "state")
        os.environ["SERVER_MANAGER_BACKUP_DIR"] = str(self.root / "backups")
        self.archive = self.root / "archive"
        self.archive.mkdir()
        cfg = default_config()
        cfg["storage"]["mount_point"] = str(self.archive)
        cfg["storage"]["expected_uuid"] = "22222222-2222-2222-2222-222222222222"
        save_config(cfg)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _mounted_handler(self, *, unit_enabled: str = "enabled", unit_active: str = "active"):
        def handler(cmd, _):
            if cmd[0] == "findmnt":
                if cmd[-1] == "/":
                    return 0, json.dumps({"filesystems": [{"target": "/", "source": "/dev/nvme0n1p1", "fstype": "ext4"}]}), ""
                return 0, json.dumps({
                    "filesystems": [{
                        "target": str(self.archive),
                        "source": "/dev/sdc1",
                        "fstype": "ext4",
                        "uuid": "22222222-2222-2222-2222-222222222222",
                        "options": "rw",
                    }]
                }), ""
            if cmd[:2] == ("systemctl", "show"):
                return 0, f"LoadState=loaded\nActiveState={unit_active}\nUnitFileState={unit_enabled}\n", ""
            if cmd[:2] == ("docker", "ps"):
                return 0, "", ""
            return 0, "", ""
        return handler

    def test_autostart_is_strictly_independent_from_start_and_stop(self) -> None:
        runner = FakeCommandRunner(handler=self._mounted_handler(unit_enabled="enabled", unit_active="active"))
        # Stopping MUST NOT call disable
        control_app(runner, "immich", "stop")
        cmds = [c[0] for c in runner.calls]
        self.assertIn(("systemctl", "stop", "server-manager-immich.service"), cmds)
        self.assertFalse(any("disable" in c for c in cmds))

        # Disabling autostart MUST NOT call stop or --now
        runner.calls.clear()
        set_app_autostart(runner, "immich", False)
        cmds = [c[0] for c in runner.calls]
        self.assertIn(("systemctl", "disable", "server-manager-immich.service"), cmds)
        self.assertFalse(any("--now" in c or "stop" in c or "start" in c for c in cmds))

        # Starting MUST NOT call enable
        runner.calls.clear()
        control_app(runner, "immich", "start")
        cmds = [c[0] for c in runner.calls]
        self.assertIn(("systemctl", "start", "server-manager-immich.service"), cmds)
        self.assertFalse(any("enable" in c for c in cmds))

    def test_start_app_blocked_when_mount_guard_fails(self) -> None:
        def unmounted(cmd, _):
            if cmd[0] == "findmnt":
                return 0, json.dumps({"filesystems": [{"target": "/", "source": "/dev/nvme0n1p1", "fstype": "ext4"}]}), ""
            return 0, "", ""

        runner = FakeCommandRunner(handler=unmounted)
        with self.assertRaises(MountGuardError):
            control_app(runner, "immich", "start")

    def test_uninstall_purge_requires_exact_data_path_confirmation(self) -> None:
        runner = FakeCommandRunner(handler=self._mounted_handler())
        with self.assertRaises(SecurityError):
            uninstall_app(runner, "immich", mode="purge_all", confirm_data_path="/wrong/path", confirm_purge=True)

        # Default keep_all preserves data
        (self.archive / "immich" / "library").mkdir(parents=True)
        marker = self.archive / "immich" / "library" / "keep.jpg"
        marker.write_bytes(b"123")
        res = uninstall_app(runner, "immich", mode="keep_all")
        self.assertTrue(res["data_preserved"])
        self.assertTrue(marker.is_file())

    def test_seahub_onlyoffice_jwt_diagnostics_never_leaks_secret(self) -> None:
        secret = "SUPER_SECRET_JWT_9876543210"
        sdir = self.root / "etc" / "stacks" / "seafile"
        sdir.mkdir(parents=True)
        (sdir / ".env").write_text(f"ONLYOFFICE_JWT='{secret}'\n", encoding="utf-8")

        seahub = self.archive / "seafile" / "data" / "seafile" / "conf" / "seahub_settings.py"
        seahub.parent.mkdir(parents=True)
        seahub.write_text("CUSTOM_SETTING = 'keep-me'\n", encoding="utf-8")
        update_seahub_settings(seahub, onlyoffice_jwt=secret, csrf_origins=["http://nas.local:8080", "https://nas.ts.net:8443"])
        self.assertIn("CUSTOM_SETTING = 'keep-me'", seahub.read_text(encoding="utf-8"))

        site = self.root / "server-manager-seafile.conf"
        site.write_text(render_seafile_nginx_conf())

        def handler(cmd, _):
            self.assertNotIn("editor-callback/", cmd[-1])
            if cmd[0] == "curl" and "api2/ping" in cmd[-1]:
                return 0, '"pong"', ""
            if cmd[0] == "curl" and "healthcheck" in cmd[-1]:
                return 0, "true", ""
            if cmd[0] == "curl" and "documenteditor/main/index.html" in cmd[-1]:
                return 0, "200 text/html\n", ""
            if cmd[0] == "curl" and "api.js" in cmd[-1]:
                return 0, "HTTP/1.1 200 OK\n", ""
            if cmd[:3] == ("docker", "exec", "seafile-onlyoffice"):
                return 0, '"pong"', ""
            if cmd[:3] == ("tailscale", "serve", "status"):
                return 0, json.dumps({"Web": {"nas.ts.net:8443": {}}}), ""
            return 0, "", ""

        runner = FakeCommandRunner(handler=handler)
        diag = diagnose_onlyoffice_integration(runner, site=site)
        self.assertTrue(diag["ok"])
        serialized = json.dumps(diag)
        self.assertNotIn(secret, serialized)
        conf = site.read_text()
        for broken in (
            conf.replace("location = /onlyoffice/editor-callback/", "# location = /onlyoffice/editor-callback/"),
            conf.replace("18080;", "18080/;"),
            conf.replace("18080;", "16233;"),
        ):
            site.write_text(broken)
            diag = diagnose_onlyoffice_integration(runner, site=site)
            self.assertFalse(diag["ok"])
            self.assertEqual([c["id"] for c in diag["checks"] if not c["ok"]], ["onlyoffice_callback"])

    def test_onlyoffice_prefix_in_one_header_and_generated_template(self):
        conf = render_seafile_nginx_conf()
        self.assertIn("X-Forwarded-Host $http_host/onlyoffice;", conf)
        self.assertIn('X-Forwarded-Prefix "";', conf)
        template = Path(__file__).resolve().parents[2] / "templates/nginx/seafile-onlyoffice.conf.example"
        self.assertEqual(template.read_text(), conf)

    def test_onlyoffice_save_uses_seahub_with_intact_uri(self):
        conf = render_seafile_nginx_conf(seafile_internal_port=19081, onlyoffice_internal_port=19082)
        callback = conf.split("location = /onlyoffice/editor-callback/ {", 1)[1].split("}", 1)[0]
        self.assertIn("proxy_pass http://127.0.0.1:19081;", callback)
        self.assertIn("proxy_set_header Host $http_host;", callback)
        editor = conf.split("location ^~ /onlyoffice/ {", 1)[1].split("}", 1)[0]
        self.assertIn("proxy_pass http://127.0.0.1:19082/;", editor)

    def test_onlyoffice_editor_checks_version_redirect_without_leaving_proxy(self):
        base = "http://127.0.0.1:8080/onlyoffice/"
        path = "web-apps/apps/documenteditor/main/index.html"
        for prefix, status, expected, requests in [
            (base, "200 text/html; charset=utf-8", True, 2),
            (base, "404 text/html", False, 2),
            (base+"onlyoffice/", "200 text/html", False, 1),
            ("https://other.invalid/", "200 text/html", False, 1),
        ]:
            with self.subTest(prefix=prefix,status=status):
                def handler(cmd, _):
                    if cmd[-1] == base+path:
                        return 0, "302 text/html\n"+prefix+"8.1.0-169/"+path, ""
                    return 0, status+"\n", ""
                runner = FakeCommandRunner(handler=handler)
                ok, detail = _check_editor_page(runner,8080)
                self.assertEqual(ok,expected)
                self.assertEqual(len(runner.calls),requests)
                if "onlyoffice/onlyoffice" in prefix:
                    self.assertIn("Podwójne",detail)

    def test_samba_user_roles_no_sudo_password_on_stdin_and_share_validation(self) -> None:
        runner = FakeCommandRunner()
        secret = "MySmbPass123!"
        res = manage_samba_user(runner, "add", {"username": "janek", "password": secret, "role": "share_admin"})
        self.assertEqual(res["group"], "smb-admins")
        # Password MUST NOT appear in argv, ONLY in stdin
        for cmd, stdin_val in runner.calls:
            self.assertFalse(any(secret in arg for arg in cmd))
            self.assertNotIn("sudo", cmd)
        smb_call = next(c for c in runner.calls if c[0][0] == "smbpasswd")
        self.assertEqual(smb_call[1], f"{secret}\n{secret}\n")

        # Share must reject .server-manager path and rollback if testparm fails
        with self.assertRaises(SecurityError):
            save_samba_share(runner, {"name": "bad", "path": "/srv/archive/.server-manager"})

        main_conf = self.root / "smb.conf"
        main_conf.write_text("[global]\n[legacy]\n   path = /srv/legacy\n", encoding="utf-8")
        managed_conf = self.root / "managed.conf"
        share_dir = self.root / "sharedata"
        fail_runner = FakeCommandRunner(handler=lambda cmd, _: (1, "", "bad syntax") if cmd[0] == "testparm" else (0, "", ""))
        with self.assertRaises(AppError):
            save_samba_share(fail_runner, {"name": "media", "path": str(share_dir)}, main_conf=main_conf, managed_conf=managed_conf)
        # Main conf rolled back preserving unmanaged [legacy]
        self.assertIn("[legacy]", main_conf.read_text(encoding="utf-8"))
        # Rendered config never uses chmod 777
        rendered = render_managed_shares_conf([{"name": "media", "path": str(share_dir), "enabled": True}])
        self.assertIn("directory mask = 2770", rendered)
        self.assertNotIn("0777", rendered)

    def test_tailscale_serve_protects_external_rules_and_gates_funnel(self) -> None:
        def handler(cmd, _):
            if cmd[:3] == ("tailscale", "serve", "status"):
                return 0, json.dumps({"TCP": {"443": {"HTTPS": True}}}), ""
            if cmd[:3] == ("tailscale", "status", "--json"):
                return 0, json.dumps({"BackendState": "Running", "Self": {"HostName": "nas", "DNSName": "nas.ts.net.", "TailscaleIPs": ["100.64.0.5"]}}), ""
            if cmd[:2] == ("systemctl", "show"):
                return 0, "LoadState=loaded\nActiveState=active\nUnitFileState=enabled\n", ""
            return 0, "", ""

        runner = FakeCommandRunner(handler=handler)
        st = get_tailscale_status(runner)
        self.assertEqual(st["ipv4"], "100.64.0.5")
        self.assertEqual(st["external_serve_ports"], [443])

        # Refuses overwriting external port 443
        with self.assertRaises(ConflictError):
            save_serve_service(runner, {"name": "Conflict", "protocol": "https", "tailscale_port": 443, "local_port": 8080})
        # Refuses Funnel without explicit public exposure ack
        with self.assertRaises(SecurityError):
            save_serve_service(runner, {"name": "Public", "protocol": "https", "tailscale_port": 8443, "local_port": 8080, "funnel": True})
        # Stop daemon NEVER calls logout
        runner.calls.clear()
        control_tailscale(runner, "stop")
        self.assertFalse(any("logout" in c[0] for c in runner.calls))

    def test_nginx_dashboard_renders_dynamic_urls_and_rolls_back_on_nginx_t_fail(self) -> None:
        webroot = self.root / "www"
        avail = self.root / "sites-available"
        enabled = self.root / "sites-enabled"
        avail.mkdir()
        enabled.mkdir()

        runner = FakeCommandRunner(handler=lambda cmd, _: (0, (webroot / "index.html").read_text(), "")
                                   if cmd[0] == "curl" else (0, "", ""))
        res = save_dashboard_config(
            runner,
            {
                "enabled": True,
                "port": 80,
                "server_name": "Moj Serwer",
                "title": "Witaj",
                "subtitle": "Opis",
                "logo_text": "M",
                "theme": "dark",
                "buttons": [{"id": "sf", "name": "Seafile", "local_port": 8080, "remote_url": "https://nas.ts.net:8443", "visible": True, "order": 1}],
            },
            webroot=webroot,
            sites_available=avail,
            sites_enabled=enabled,
        )
        self.assertTrue(res["saved"])
        html_out = (webroot / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-remote-url="https://nas.ts.net:8443"', html_out)
        self.assertTrue((avail / "server-manager-dashboard.conf").is_file())

        bad_runner = FakeCommandRunner(handler=lambda cmd, _: (1, "", "nginx syntax error") if cmd == ("nginx", "-t") else (0, "", ""))
        with self.assertRaises(AppError):
            save_dashboard_config(bad_runner, {"reset_defaults": True}, webroot=webroot, sites_available=avail, sites_enabled=enabled)

    def test_system_boot_mode_power_button_and_confirm_reboot(self) -> None:
        no_gui_runner = FakeCommandRunner(
            handler=lambda cmd, _: (0, "LoadState=not-found\nActiveState=inactive\n", "") if cmd[:2] == ("systemctl", "show") else (0, "multi-user.target\n", "")
        )
        with self.assertRaises(ValidationError):
            set_boot_mode(no_gui_runner, mode="graphical", scope="default")

        dropin = self.root / "logind.conf.d" / "90-server-manager-power.conf"
        p_res = set_power_button_config(no_gui_runner, "poweroff", dropin_path=dropin)
        self.assertEqual(p_res["action"], "poweroff")
        self.assertIn("HandlePowerKey=poweroff", dropin.read_text(encoding="utf-8"))

        with self.assertRaises(SecurityError):
            system_power_action(no_gui_runner, "reboot", confirmed=False)

    def test_backup_export_import_and_streaming_bundle(self) -> None:
        exported = export_configuration()
        self.assertEqual(exported["schema_version"], 1)
        res = import_configuration(exported)
        self.assertTrue(res["imported"])

        runner = FakeCommandRunner(handler=lambda cmd, _: (0, "false", "") if cmd[:2] == ("docker", "inspect") else (0, "", ""))
        manifest = run_streaming_backup(runner, target_dir=str(self.root / "bkp"), scope="config")
        self.assertEqual(len(manifest["artifacts"]), 1)
        self.assertEqual(len(manifest["artifacts"][0]["sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
