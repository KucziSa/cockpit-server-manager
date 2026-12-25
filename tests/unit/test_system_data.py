"""Both disk policies and data-preserving cleanup, with disposable filesystem fixtures."""
from pathlib import Path
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from backend.apps import cleanup, manager as apps
from backend.cli import dispatch
from backend.core.config import default_config, load_config, save_config
from backend.core.errors import ConflictError, MountGuardError, SecurityError
from backend.core.files import render_dotenv
from backend.seafile.manager import render_seafile_nginx_conf
from backend.storage import guard, manager
from tests.helpers import FakeCommandRunner


class SystemData(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.data = self.root/"server-manager-data"
        self.enterContext(patch.dict(os.environ, SERVER_MANAGER_CONFIG_DIR=str(self.root/"config"),
            SERVER_MANAGER_STATE_DIR=str(self.root/"state"),SERVER_MANAGER_BACKUP_DIR=str(self.root/"backups")))
        self.enterContext(patch.object(guard,"SYSTEM_DATA",self.data))
        self.enterContext(patch.object(manager,"SYSTEM_DATA",self.data))
        self.enterContext(patch.object(cleanup,"NGINX",self.root/"nginx"))
        self.enterContext(patch.object(apps,"systemd_unit_path",side_effect=lambda name:self.root/apps.APP_SPECS[name]["unit"]))
        self.uuid = "system-123"
        self.project = ""
        self.runner = FakeCommandRunner(handler=self.handle)
        self.payload = dict(confirmed=True, uuid=self.uuid, previous_path="/srv/archive",previous_uuid="")
        save_config(default_config())

    def handle(self,cmd,_):
        if cmd[0]=="findmnt":
            return 0,json.dumps({"filesystems":[dict(target="/",source="/dev/sda1",uuid=self.uuid,
                                                   fstype="ext4",options="rw")]}),""
        if cmd[:3]==("docker","ps","-aq"):
            if cmd[-1].startswith("ancestor="):
                return 0,"shared" if "machine-learning" in cmd[-1] else "",""
            return 0,self.project,""
        if cmd[-1]=="--images":
            return 0,"ghcr.io/immich-app/immich-server:v4.0.1\nghcr.io/immich-app/immich-machine-learning:v4.0.1\nseafileltd/seafile-mc:13.0.12\npostgres:15\nredis:7\n",""
        return 0,"",""

    def choose(self):
        dispatch(["storage","select-system"],self.payload,self.runner)

    def test_explicit_opt_in_and_guard(self):
        with self.assertRaises(MountGuardError):
            guard.verify_mount_guard(self.runner)
        self.assertFalse(self.data.exists())
        self.choose()
        for app in ("immich","seafile"):
            result = dispatch(["storage","verify-guard","--app",app],runner=self.runner)
            self.assertTrue(result["ok"])
            self.assertEqual(result["mount_point"],str(self.data))
        self.assertEqual(dispatch(["storage","location"],runner=self.runner)["mount_point"],str(self.data))
        self.assertFalse(any(c[0] in ("mount","umount","mkfs","parted") for c,_ in self.runner.calls))
        self.uuid="another"
        with self.assertRaises(MountGuardError):
            guard.verify_mount_guard(self.runner,app="immich")

    def test_missing_directory_no_fallback(self):
        self.choose()
        self.data.rmdir()
        with self.assertRaises(MountGuardError):
            guard.verify_mount_guard(self.runner)
        with self.assertRaises(MountGuardError):
            guard.verify_mount_guard(self.runner,mount_point="/srv/archive")
        self.assertFalse(self.data.exists())

    def test_symlink_and_stale_selection(self):
        with self.assertRaises(SecurityError):
            manager.select_system_disk(self.runner,dict(self.payload,confirmed=False))
        with self.assertRaises(ConflictError):
            manager.select_system_disk(self.runner,dict(self.payload,previous_uuid="changed"))
        self.data.symlink_to(self.root)
        with self.assertRaises(SecurityError):
            self.choose()

    def test_stopped_project_blocks_switch(self):
        self.project="stopped"
        with self.assertRaises(ConflictError):
            self.choose()
        self.assertFalse(self.data.exists())
        self.assertEqual(load_config()["storage"]["mode"],"external")

    def install(self,name):
        self.choose()
        stack = apps.stack_dir_for(name)
        stack.mkdir(parents=True)
        (stack/"compose.yaml").write_bytes((apps.get_plugin_root()/"stacks"/name/"compose.yaml").read_bytes())
        env = dict(DATA_ROOT=str(self.data),UPLOAD_LOCATION=str(self.data/name/"library"),
                   DB_DATA_LOCATION=str(self.data/name/"postgres"),IMMICH_CACHE_LOCATION=str(self.data/name/"cache"),
                   DB_PASSWORD="exampleOnly")
        (stack/".env").write_text(render_dotenv(env))
        apps.install_systemd_unit(self.runner,name,stack_dir=stack,mount_point=str(self.data),
                                  compose_files=[stack/"compose.yaml"],systemd_dir=self.root)
        cfg = load_config()
        cfg["apps"][name].update(installed=True,version="example")
        save_config(cfg)
        return stack

    def remove(self,name):
        job = dispatch(["apps","uninstall"],dict(app=name,mode="remove_app",confirmed=True,
            confirm_data_path=str(self.data/name),uuid=self.uuid),self.runner)
        done = dispatch(["jobs","worker",job["job_id"]],runner=self.runner)
        self.assertEqual(done["state"],"done",done.get("error"))
        self.assertTrue(done["result"]["data_preserved"])
        self.assertNotIn("exampleOnly",repr(done))
        self.assertFalse(apps.systemd_unit_path(name).exists())
        self.assertFalse(load_config()["apps"][name]["installed"])
        self.assertFalse(any(any(arg in c for arg in ("-v","--volumes","prune","down")) for c,_ in self.runner.calls))
        self.assertTrue((self.data/".server-manager/secrets"/(name+".env")).is_file())

    def test_remove_immich_preserves_unknown_files_shared_images_and_data(self):
        stack=self.install("immich")
        (stack/"custom.txt").write_text("keep")
        for path in ("immich/library/example.jpg","immich/postgres/PG_VERSION","seafile/data/document"):
            f=self.data/path
            f.parent.mkdir(parents=True)
            f.write_bytes(b"keep")
        self.remove("immich")
        self.assertEqual([x.name for x in stack.iterdir()],["custom.txt"])
        for path in ("immich/library/example.jpg","immich/postgres/PG_VERSION","seafile/data/document"):
            self.assertEqual((self.data/path).read_bytes(),b"keep")
        removed = [c[-1] for c,_ in self.runner.calls if c[:3]==("docker","image","rm")]
        self.assertEqual(removed,["ghcr.io/immich-app/immich-server:v4.0.1"])
        self.assertEqual(apps.get_app_status(self.runner,"immich")["install_state"],"not_installed_data_found")

    def test_remove_seafile_preserves_user_files_and_only_removes_owned_proxy(self):
        stack=self.install("seafile")
        site=cleanup.NGINX/"sites-available/server-manager-seafile.conf"
        link=cleanup.NGINX/"sites-enabled"/site.name
        site.parent.mkdir(parents=True)
        link.parent.mkdir(parents=True)
        site.write_text(render_seafile_nginx_conf())
        link.symlink_to(site)
        other=link.parent/"custom.conf"
        other.write_text("custom")
        markers = [self.data/"seafile"/folder/"marker" for folder in ("data","mysql","onlyoffice/postgres","onlyoffice/lib")]
        for f in markers:
            f.parent.mkdir(parents=True)
            f.write_bytes(b"data")
        self.remove("seafile")
        self.assertFalse(stack.exists() or link.is_symlink() or site.exists())
        self.assertEqual(other.read_text(),"custom")
        for f in markers:
            self.assertEqual(f.read_bytes(),b"data")

    def test_switch_and_restore_v3_then_migrate_v4(self):
        from tests.unit.test_storage_and_recovery import SAMPLE_LSBLK
        from backend.immich import migration as m
        from backend.immich.manager import install_immich
        from backend.core.files import parse_dotenv

        self.choose()
        library=self.data/"immich/library"
        db=self.data/"immich/postgres"
        library.mkdir(parents=True)
        (library/"photo").write_bytes(b"keep")
        (db/"base").mkdir(parents=True)
        (db/"global").mkdir()
        (db/"global/pg_control").write_bytes(b"example")
        (db/"PG_VERSION").write_text("14")
        second=self.root/"external"
        second.mkdir()
        other_uuid="22222222-2222-2222-2222-222222222222"
        def handle(cmd,stdin):
            if cmd[0]=="lsblk":
                return 0,json.dumps(SAMPLE_LSBLK),""
            if cmd[0]=="findmnt" and cmd[-1]==str(second):
                return 0,json.dumps(dict(filesystems=[dict(target=str(second),uuid=other_uuid,
                    fstype="ext4",source="/dev/sdc1",options="rw")])),""
            if "sh" in cmd:
                return 0,("3.2.2" if "version-check" in cmd else "140012"),""
            if cmd[0]=="du":
                return 0,"100",""
            if cmd[:2]==("docker","inspect"):
                return 0,json.dumps(["POSTGRES_USER=postgres","POSTGRES_DB=immich","POSTGRES_PASSWORD=testOnly"]),""
            return self.handle(cmd,stdin)
        self.runner.handler=handle
        def unit(*args,**kw):
            return apps.install_systemd_unit(*args,systemd_dir=self.root,**kw)
        self.enterContext(patch("backend.immich.manager.install_systemd_unit",side_effect=unit))
        install_immich(self.runner,recovery_mode=True,hwaccel="none",version="v3.2.2",db_password="testOnly")
        switch=dict(device_path="/dev/sdc1",mount_point=str(second),persist_fstab=False,expected_uuid=other_uuid)
        with self.assertRaises(ConflictError):
            manager.mount_existing_partition(self.runner,**switch)
        self.remove("immich")
        manager.mount_existing_partition(self.runner,**switch)
        self.assertEqual(load_config()["storage"]["mode"],"external")
        self.assertFalse(load_config()["apps"]["immich"]["version"])
        self.assertFalse((second/"immich").exists())
        manager.select_system_disk(self.runner,dict(self.payload,previous_path=str(second),previous_uuid=other_uuid))
        status=apps.get_app_status(self.runner,"immich")
        self.assertEqual(status["setup"]["previous"],"v3.2.2")
        self.assertTrue(status["setup"]["has_password"])
        install_immich(self.runner,recovery_mode=True,hwaccel="none")
        meta=m.load_immich_versions()
        containers=[dict(name=v,compose_service=k,id=k,compose_project="immich",running=True,
                         volumes=[],image=meta["legacy_postgres_image"]) for k,v in m.SERVICES.items()]
        for c in containers:
            if c["compose_service"]=="database":
                c["volumes"]=[dict(type="bind",source=str(db),destination="/var/lib/postgresql/data")]
            if c["compose_service"]=="immich-server":
                c["volumes"]=[dict(type="bind",source=str(library),destination="/data")]
        live=dict(apps.get_app_status(self.runner,"immich"),unit_loaded=True,runtime_state="running",
                  health="healthy",containers=containers)
        self.runner.dump=lambda args,path,timeout:path.write_bytes(b"-- PostgreSQL database cluster dump complete")
        with patch.object(m,"get_app_status",side_effect=[live,live,live,dict(live,version=meta["default_version"])]):
            plan=m.plan(self.runner,"migrate-v4")
            result=m.migrate(self.runner,"migrate-v4",dict(plan,confirmed=True),lambda line:None)
        self.assertEqual(result["postgres"],"14")
        env=parse_dotenv((apps.stack_dir_for("immich")/".env").read_text())
        self.assertEqual(env["IMMICH_VERSION"],meta["default_version"])
        self.assertEqual((library/"photo").read_bytes(),b"keep")

    def test_cleanup_rejects_mismatched_paths_and_missing_consent(self):
        stack=self.install("immich")
        with self.assertRaises(SecurityError):
            apps.uninstall_app(self.runner,"immich",mode="remove_app")
        with self.assertRaises(ConflictError):
            apps.uninstall_app(self.runner,"immich",mode="remove_app",confirmed=True,
                               confirm_data_path="/other",expected_uuid=self.uuid)
        self.assertTrue((stack/".env").is_file())
        self.assertFalse(any("stop" in c or "rm" in c for c,_ in self.runner.calls))
