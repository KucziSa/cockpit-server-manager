import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from backend.cli import dispatch
from backend.core.config import default_config, save_config
from backend.core.bundle import create_files, generate
from backend.core.errors import AppError, ConflictError, SecurityError, MountGuardError
from backend.core.runner import CommandRunner
from backend.core.locks import operation_lock
from backend.apps.manager import update_images
from backend.backup.manager import run_streaming_backup
from backend.nginx.registry import build_registry
from backend.ssh import manager as ssh
from backend.storage.manager import mount_existing_partition
from tests.helpers import FakeCommandRunner
from tests.unit.test_storage_and_recovery import SAMPLE_LSBLK


class SafetyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, SERVER_MANAGER_STATE_DIR=str(self.root / "state"),
                         SERVER_MANAGER_CONFIG_DIR=str(self.root / "config"),
                         SERVER_MANAGER_BACKUP_DIR=str(self.root / "backups"))
        env.start()
        self.addCleanup(env.stop)
        self.cfg = default_config()
        self.cfg["storage"]["mount_point"] = str(self.root / "archive")
        save_config(self.cfg)

    def test_worker_end_to_end_and_no_replay(self):
        fake = FakeCommandRunner()
        queued = dispatch(["backup","run"], {"scope":"config","target_dir":str(self.root / "output")}, fake)
        args = ["jobs", "worker", queued["job_id"]]
        job = dispatch(args, runner=fake)
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertTrue(Path(job["result"]["bundle_dir"], "backup-manifest.json").exists())
        with self.assertRaises(ConflictError):
            dispatch(args, runner=fake)

    def test_exclusion_across_threads(self):
        def other():
            with operation_lock("immich"):
                self.fail("competing operation admitted")
        with operation_lock("immich"), ThreadPoolExecutor(1) as pool:
            with self.assertRaises(ConflictError):
                pool.submit(other).result()

    def test_archive_collision_and_sql_failure_not_marked_success(self):
        with self.assertRaises(ConflictError):
            run_streaming_backup(FakeCommandRunner(),target_dir=str(self.root / "archive" / "copy"))
        fake = FakeCommandRunner(handler=lambda *_: (1,"","unavailable"))
        with self.assertRaises(ConflictError):
            run_streaming_backup(fake,target_dir=str(self.root / "other"))
        self.assertFalse(list(self.root.rglob("backup-manifest.json")))

    def test_dump_binary_and_partial_failure(self):
        out = self.root / "data.sql"
        cmd = [sys.executable, "-c", "import sys; sys.stdout.buffer.write(bytes(range(256)))"]
        CommandRunner().dump(cmd,out)
        self.assertEqual(out.read_bytes(), bytes(range(256)))
        self.assertEqual(out.stat().st_mode & 511, 0o600)
        partial = self.root / "partial"
        with self.assertRaises(AppError):
            CommandRunner().dump([*cmd[:2], "print('incomplete'); raise SystemExit(1)"],partial)
        self.assertFalse(partial.exists())

    def test_mount_collision_and_rollback(self):
        fstab = self.root / "fstab"
        fstab.write_text("# existing\n")
        def handle(cmd, _):
            if cmd[0] == "lsblk":
                return 0,json.dumps(SAMPLE_LSBLK),""
            if cmd[0] == "findmnt" and "--verify" not in cmd:
                return 0,json.dumps({"filesystems":[{"target":str(self.root / "archive") if occupied[0] else "/","uuid":"wrong"}]}),""
            if "--verify" in cmd:
                return 1, "", "invalid fstab"
            return 0,"",""
        for occupied in ([True],[False]):
            fake = FakeCommandRunner(handler=handle)
            with self.assertRaises(AppError):
                mount_existing_partition(fake,device_path="/dev/sdc1",mount_point=str(self.root / "archive"),fstab_path=fstab)
            self.assertEqual(fstab.read_text(),"# existing\n")
            self.assertFalse(any(c[0][0]=="mount" for c in fake.calls))

    def test_direct_container_start_requires_guard(self):
        raw = [{"Name":"/immich_server","Id":"123","Config":{}}]
        fake = FakeCommandRunner(handler=lambda cmd,_: (0,json.dumps(raw),"") if cmd[0]=="docker" else (1,"",""))
        with self.assertRaises(MountGuardError):
            dispatch(["docker","start"],{"name":"immich_server"},fake)
        self.assertFalse(any(c[:2]==("docker","start") for c,_ in fake.calls))

    def test_pull_error_preserves_environment(self):
        (self.root / ".env").write_text("V=1")
        fake=FakeCommandRunner(handler=lambda c,_: (1,"","failed") if "pull" in c else (0,"{}",""))
        with self.assertRaises(AppError):
            update_images(fake,["docker","compose"],self.root,"V=2","immich",True,None)
        self.assertEqual((self.root / ".env").read_text(),"V=1")
        self.assertFalse((self.root / ".env.pending").exists())
        self.assertFalse(any("up" in c for c,_ in fake.calls))

    def test_bundle_new_files_and_collision(self):
        files=generate(dict(email="a@example.net",password="ExampleOnly123!",mount="/srv/archive",port=8080,immich_port=2283))["files"]
        create_files(self.root,files)
        for name in files:
            self.assertEqual((self.root / name).stat().st_mode & 511,0o600)
            self.assertNotIn("CHANGE_ME",files[name])
        with self.assertRaises(RuntimeError):
            create_files(self.root,files)

    def test_registry_live_ports_and_private_fields(self):
        def handle(cmd,_):
            if cmd[0]=="docker": return 0,"0.0.0.0:3000",""
            if cmd[0]=="nginx": return 0,"server {\n listen 8181;\n proxy_pass http://127.0.0.1:18080;\n}",""
            return 0,"",""
        ts={"magic_dns":"example.test.ts.net","connected":True,"peers":["private"],"serve_live":{
            "TCP":{"8443":{"HTTPS":True}},"Web":{"example.test.ts.net:8443":{"Handlers":{"/":{"Proxy":"http://127.0.0.1:3000"}}}}}}
        with patch("backend.nginx.registry.get_tailscale_status",return_value=ts):
            info = build_registry(FakeCommandRunner(handler=handle),self.cfg)
        self.assertEqual(info["immich"],{"port":3000,"remote":"https://example.test.ts.net:8443/"})
        self.assertEqual(info["seafile"]["port"],8181)
        self.assertNotIn("private",json.dumps(info))

    def test_ssh_trial_and_rollback(self):
        site=self.root / "port.conf"
        def handle(cmd,_):
            if cmd[0]=="dpkg-query": return 0,"installed 1.0",""
            if cmd[0]=="systemctl" and cmd[1]=="show":
                return 0,"ActiveState=" + ("inactive" if cmd[2]=="ssh.socket" else "active"),""
            ports=[22,2222] if site.exists() else [22]
            if cmd[:2]==("/usr/sbin/sshd","-T"):
                return 0,"".join(f"port {p}\n" for p in ports),""
            if "-ltnp" in cmd:
                return 0,"".join(f'LISTEN 0 128 0.0.0.0:{p} *:* users:(("sshd",pid=10))\n' for p in ports),""
            return 0,"",""
        fake=FakeCommandRunner(handler=handle)
        with patch.object(ssh,"DROP_IN",site):
            ssh.manage(fake,"add-port",{"port":2222})
            pending=ssh.status(fake)["pending"]
            self.assertEqual(pending["ports"],[22,2222])
            self.assertTrue(any("--on-active=180s" in c for c,_ in fake.calls))
            with self.assertRaises(SecurityError):
                ssh.manage(fake,"confirm",{"id":pending["id"]})
            ssh.manage(fake,"rollback",{"id":pending["id"]})
            self.assertFalse(site.exists())
            self.assertIsNone(ssh.status(fake)["pending"])

    def test_create_only_selected_tree_and_refuse_symlink(self):
        from backend.storage.manager import ensure_archive_directories, inspect_data_directory
        mp = self.root / "archive"
        mp.mkdir()
        ensure_archive_directories(mp, app="immich")
        for child in ("cache", "library", "postgres"):
            self.assertTrue((mp / "immich" / child).is_dir())
        self.assertFalse((mp / "seafile").exists())
        ensure_archive_directories(mp, app="seafile")
        self.assertTrue((mp / "seafile/onlyoffice/postgres").is_dir())
        self.assertFalse(inspect_data_directory(mp)["seafile"]["found"])
        marker = mp / "immich/library/user.jpg"
        marker.write_text("keep")
        ensure_archive_directories(mp, app="immich")
        self.assertEqual(marker.read_text(), "keep")
        (mp / "immich/cache").rmdir()
        (mp / "immich/cache").symlink_to(self.root)
        with self.assertRaises(SecurityError):
            ensure_archive_directories(mp, app="immich")

    def test_no_folder_creation_with_unverified_disk(self):
        for app in ("immich", "seafile"):
            runner = FakeCommandRunner()
            queued = dispatch([app, "install"], {}, runner)
            result = dispatch(["jobs", "worker", queued["job_id"]], runner=runner)
            self.assertEqual(result["error"]["code"], "MOUNT_GUARD_FAILED")
        self.assertFalse((self.root / "archive").exists())

    def test_update_jobs_keep_autostart_and_runtime(self):
        files = generate(dict(email="test@example.net", password="ExampleOnly123!", mount="/srv/archive",
                              port=8080, immich_port=2283))["files"]
        mp = self.root / "archive"
        mp.mkdir()
        create_files(self.root, files)
        for app in ("immich", "seafile"):
            for running in (True, False):
                fake = FakeCommandRunner(handler=lambda cmd, _: (0, "{}" if "config" in cmd else "", ""))
                data = {"external":False, "autostart":False, "runtime_state":"running" if running else "stopped",
                        "compose_dir": str(self.root / app)}
                guard = {"mount_point": str(mp)}
                payload = {"version":"v4.0.2"} if app == "immich" else {}
                queued = dispatch([app, "update"], payload, fake)
                with (patch(f"backend.{app}.manager.get_app_status", return_value=data),
                      patch(f"backend.{app}.manager.verify_mount_guard", return_value=guard),
                      patch("backend.apps.manager.verify_mount_guard", return_value=guard)):
                    done = dispatch(["jobs", "worker", queued["job_id"]], runner=fake)
                self.assertEqual(done["state"], "done", done.get("error"))
                self.assertIn("3/4", done["log"])
                self.assertNotIn("ExampleOnly", str(done))
                commands = [cmd for cmd, _ in fake.calls]
                self.assertTrue(any("pull" in cmd and "--env-file" in cmd for cmd in commands))
                self.assertEqual(any("up" in cmd and "--wait" in cmd for cmd in commands), running)
                self.assertFalse(any({"enable","disable","stop"} & set(cmd) for cmd in commands))
                self.assertFalse(done["result"]["autostart_preserved"])

    def test_nginx_job_blocks_busy_port_and_rolls_back_http_mismatch(self):
        from backend.nginx.manager import save_dashboard_config
        fake = FakeCommandRunner(binaries={"ss"}, handler=lambda c,_: (0, "LISTEN" if c[0]=="ss" else "", ""))
        queued = dispatch(["nginx","install"], self.cfg["dashboard"], fake)
        failed = dispatch(["jobs","worker",queued["job_id"]],runner=fake)
        self.assertEqual(failed["state"],"error")
        self.assertFalse(any(c[0]=="apt-get" for c,_ in fake.calls))
        available, enabled, www = (self.root / d for d in ("available","enabled","www"))
        available.mkdir()
        enabled.mkdir()
        other = enabled / "other.conf"
        other.write_text("keep")
        with patch("backend.nginx.manager.time.sleep"), self.assertRaises(AppError):
            save_dashboard_config(FakeCommandRunner(), self.cfg["dashboard"], webroot=www,
                                  sites_available=available, sites_enabled=enabled)
        self.assertEqual(list(enabled.iterdir()), [other])
        self.assertFalse((www/"index.html").exists())

    def test_seafile_proxy_rollback(self):
        from backend.seafile.manager import _install_nginx_site
        available, enabled = self.root/"available", self.root/"enabled"
        available.mkdir()
        enabled.mkdir()
        site = available / "site.conf"
        site.write_text("existing")
        fake = FakeCommandRunner(handler=lambda c,_: (1,"","failed") if c[0]=="systemctl" else (0,"",""))
        for previous in ("existing", "# Managed by server-manager\nprevious"):
            site.write_text(previous)
            with self.assertRaises(AppError):
                _install_nginx_site(fake,site.name,"new",sites_available=available,sites_enabled=enabled)
            self.assertEqual(site.read_text(),previous)
            self.assertFalse((enabled/site.name).is_symlink())

    def test_tailscale_ipv4_fallback_and_package_simulation(self):
        def handler(cmd, _):
            if cmd[:2] == ("systemctl", "show"):
                return 0,"ActiveState=active\n",""
            if cmd == ("tailscale", "ip", "-4"):
                return 0,"100.70.80.90\n",""
            if "-s" in cmd:
                return 0,"Inst other-package (1.0)",""
            return 0,"",""
        fake = FakeCommandRunner(handler=handler)
        self.assertEqual(dispatch(["tailscale","status"],runner=fake)["ipv4"],"100.70.80.90")
        queued = dispatch(["tailscale","update"],runner=fake)
        failed = dispatch(["jobs","worker",queued["job_id"]],runner=fake)
        self.assertEqual(failed["error"]["code"],"CONFLICT")
        self.assertFalse(any("--download-only" in c for c,_ in fake.calls))

    def test_portable_manifest_retains_other_app_on_recovery(self):
        from backend.core.config import sync_portable_manifest
        mp = self.root / "archive"
        mp.mkdir()
        self.cfg["apps"]["seafile"]["version"] = "13.0.12"
        manifest = sync_portable_manifest(self.cfg)
        self.cfg["apps"]["seafile"]["version"] = ""
        self.cfg["apps"]["immich"]["installed"] = True
        sync_portable_manifest(self.cfg)
        self.assertEqual(json.loads(manifest.read_text())["apps"]["seafile"]["version"], "13.0.12")

    def test_thresholds_do_not_stop_running_service(self):
        from backend.storage.guard import verify_mount_guard
        from types import SimpleNamespace
        mp = self.root / "archive"
        mp.mkdir()
        with self.assertRaises(AppError):
            dispatch(["storage","space-limits"],dict(warn=90,critical=80,block=95),FakeCommandRunner())
        dispatch(["storage","space-limits"],dict(warn=60,critical=75,block=85),FakeCommandRunner())
        def mount(_,path):
            return dict(is_mounted=True,source="system" if str(path)=="/" else "data",
                        uuid="root" if str(path)=="/" else "123",fstype="ext4")
        with (patch("backend.storage.guard.inspect_mountpoint",side_effect=mount),
              patch("backend.storage.guard.shutil.disk_usage",return_value=SimpleNamespace(free=10*1024**3,total=100*1024**3))):
            state = verify_mount_guard(FakeCommandRunner(),app="immich", expected_uuid="123")
            self.assertEqual(state["space"]["level"],"block")
            with self.assertRaises(MountGuardError):
                verify_mount_guard(FakeCommandRunner(),app="immich",expected_uuid="123",min_free_bytes=4*1024**3)

    def test_only_exact_legacy_site_can_be_replaced_and_failure_restores_link(self):
        from backend.nginx.manager import save_dashboard_config
        import hashlib
        available, enabled, www = (self.root / d for d in ("available","enabled","www"))
        available.mkdir()
        enabled.mkdir()
        site = available / "lenovo-panel"
        link = enabled / "lenovo-panel"
        site.write_text("custom reverse proxy")
        link.symlink_to(site)
        payload = dict(self.cfg["dashboard"],replace_legacy=True)
        args = dict(webroot=www,sites_available=available,sites_enabled=enabled)
        with self.assertRaises(AppError):
            save_dashboard_config(FakeCommandRunner(),payload,**args)
        self.assertEqual(link.read_text(),"custom reverse proxy")
        with patch("backend.nginx.manager.LEGACY_MULTILINE_SHA256", hashlib.sha256(b"original").hexdigest()):
            from backend.nginx.manager import _legacy_site
            site.write_text("original")
            self.assertTrue(_legacy_site(available, enabled))
            site.write_text("original\nproxy_pass http://localhost;")
            self.assertFalse(_legacy_site(available, enabled))
        site.write_text("original")
        with patch("backend.nginx.manager.LEGACY_SHA256",hashlib.sha256(site.read_bytes()).hexdigest()):
            fake = FakeCommandRunner(handler=lambda c,_: (1,"","failed") if c[0]=="nginx" else (0,"",""))
            with self.assertRaises(AppError):
                save_dashboard_config(fake,payload,**args)
            self.assertEqual(link.resolve(),site.resolve())
            ok = FakeCommandRunner(handler=lambda c,_: (0,(www/"index.html").read_text(),"") if c[0]=="curl" else (0,"",""))
            save_dashboard_config(ok,payload,**args)
            self.assertFalse(link.is_symlink())
            self.assertEqual(site.read_text(),"original")

    def test_external_stacks_report_real_images_and_do_not_offer_an_update(self):
        from backend.backup.manager import check_updates_summary
        groups = {
            "immich": [dict(name="album-1", compose_service="immich-server", managed=False, image_tag="v3")],
            "seafile": [dict(name="db", managed=False, image_tag="10.11"),
                        dict(name="office-1", image="onlyoffice/documentserver:8", image_tag="8", managed=False),
                        dict(name="files-1", compose_service="seafile", managed=False, image_tag="13")],
        }
        with (patch("backend.backup.manager.list_containers", return_value={"groups": groups}),
              patch("backend.backup.manager.check_latest_immich_version", return_value={"latest":"v4.0.1"}),
              patch("backend.backup.manager.get_tailscale_status", return_value={"installed":False,"version":""})):
            result = check_updates_summary(FakeCommandRunner())
        for app in ("immich", "seafile"):
            self.assertTrue(result[app]["external"])
            self.assertTrue(result[app]["installed"])
            self.assertFalse(result[app]["update_available"])
        self.assertEqual(result["immich"]["current"], "v3")
        self.assertEqual(result["seafile"]["current"], "13")
        self.assertEqual(result["seafile"]["onlyoffice_current"], "8")

    def test_inherited_linux_label_does_not_replace_application_tag(self):
        from backend.docker.manager import image_version
        labels = {"org.opencontainers.image.version": "24.04"}
        self.assertEqual(image_version("mirror:5000/seafileltd/seafile-mc:13.0-latest", labels), "13.0-latest")
        self.assertEqual(image_version("onlyoffice/documentserver:8.1.0.1@sha256:abc", labels), "8.1.0.1")
        self.assertEqual(image_version("mirror:5000/redis@sha256:abc", labels), "")
        self.assertEqual(image_version("ghcr.io/immich-app/immich-server:v3",
                                       {"org.opencontainers.image.version": "v3.2.2"}), "v3.2.2")
