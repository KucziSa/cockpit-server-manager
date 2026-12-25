"""Exercise the migration worker on disposable files with no Docker daemon."""
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.core.config import default_config, save_config
from backend.core.errors import ConflictError, SecurityError, ValidationError
from backend.core.files import parse_dotenv, render_dotenv
from backend.immich import migration as m
from backend.immich.manager import install_immich, same_series
from backend.immich.settings import credentials, database_release, private_export, public_settings, recovered_version
from tests.helpers import FakeCommandRunner


class ImmichWizard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, SERVER_MANAGER_CONFIG_DIR=str(base/"cfg"),
            SERVER_MANAGER_STATE_DIR=str(base/"state"), SERVER_MANAGER_BACKUP_DIR=str(base/"backups")))
        self.mp = base/"disk"
        self.root = m.stack_dir_for("immich")
        self.db = self.mp/"immich/postgres"
        self.library = self.mp/"immich/library"
        self.library.mkdir(parents=True)
        (self.library/"photo.jpg").write_bytes(b"example")
        (self.db/"base").mkdir(parents=True)
        (self.db/"global").mkdir()
        (self.db/"global/pg_control").write_bytes(b"example")
        (self.db/"PG_VERSION").write_text("14\n")
        cfg = default_config()
        cfg["storage"].update(mount_point=str(self.mp), expected_uuid="archive01")
        save_config(cfg)
        self.meta = m.load_immich_versions()
        self.env = dict(UPLOAD_LOCATION=str(self.library), DB_DATA_LOCATION=str(self.db),
            IMMICH_CACHE_LOCATION=str(self.mp/"immich/cache"), IMMICH_VERSION="v3", IMMICH_PORT="2283",
            IMMICH_POSTGRES_IMAGE=self.meta["legacy_postgres_image"], IMMICH_REDIS_IMAGE=self.meta["redis_image"],
            TZ="Europe/Warsaw", DB_USERNAME="owner", DB_DATABASE_NAME="albums", DB_PASSWORD="exampleOnly42")
        m.write_stack(self.root, self.env, False)
        self.container_password = self.env["DB_PASSWORD"]
        containers = [dict(compose_service=k, name=v, compose_project="immich", running=True,
                           restart_policy="no", id=k, volumes=[], image="") for k,v in m.SERVICES.items()]
        services = {c["compose_service"]: c for c in containers}
        services["database"].update(image=self.meta["legacy_postgres_image"],
            volumes=[dict(type="bind",source=str(self.db),destination="/var/lib/postgresql/data")])
        services["immich-server"]["volumes"] = [dict(type="bind",source=str(self.library),destination="/data")]
        self.app = dict(runtime_state="running",health="healthy",unit_loaded=True, installed=True, port=2283,
            compose_dir=str(self.root),autostart=False,version="v3.2.2",external=False,containers=containers)
        self.guard = dict(mount_point=str(self.mp),mount=dict(uuid="archive01"),free_bytes=50*m.GIB)
        self.guard_mock = self.enterContext(patch.object(m,"verify_mount_guard",return_value=self.guard))
        self.status = self.enterContext(patch.object(m,"get_app_status",return_value=self.app))
        self.logs = []
        self.runner = FakeCommandRunner(handler=self.handle)
        self.footer = b"-- PostgreSQL database cluster dump complete\n"
        self.runner.dump = lambda args,path,timeout: path.write_bytes(self.footer)

    def handle(self, cmd, _):
        if cmd[:2] == ("docker","inspect"):
            return 0,json.dumps(["POSTGRES_USER=owner","POSTGRES_DB=albums",
                                 "POSTGRES_PASSWORD="+self.container_password]),""
        if "sh" in cmd:
            return 0,"140012",""
        if cmd[0]=="du":
            return 0,"1024\tpostgres",""
        if "psql" in cmd:
            self.db.rename(self.db.with_name("old"))
            (self.db/"19").mkdir(parents=True)
            self.db.with_name("old").rename(self.db/"14.bak")
            (self.db/"19/base").mkdir()
            (self.db/"19/global").mkdir()
            (self.db/"19/global/pg_control").write_bytes(b"example")
            (self.db/"19/PG_VERSION").write_text("19\n")
            return 0,"190000",""
        return 0,"",""

    def run_migration(self, action="migrate-v4"):
        payload = m.plan(self.runner,action)
        target = self.meta["default_version"] if action=="migrate-v4" else self.app["version"]
        self.status.side_effect = [self.app, self.app, dict(self.app, external=False, version=target)]
        result = m.migrate(self.runner,action,dict(payload,confirmed=True),self.logs.append)
        for obj in (result, payload, self.logs, self.runner.calls):
            self.assertNotIn(self.container_password, repr(obj))
        return result

    def test_v4_preserves_database_and_autostart(self):
        result = self.run_migration()
        self.assertEqual(result["postgres"],"14")
        saved = Path(result["backup"])
        self.assertEqual((saved/"immich-postgres.sql").read_bytes(), self.footer)
        self.assertEqual((saved/".env").stat().st_mode & 0o777, 0o600)
        self.assertTrue((saved/"backup-manifest.json").exists())
        self.assertEqual(parse_dotenv((self.root/".env").read_text()),
                         dict(self.env,IMMICH_VERSION=self.meta["default_version"]))
        self.assertFalse(any("enable" in c or "down" in c or "psql" in c for c,_ in self.runner.calls))

    def test_pg19_only_after_v4(self):
        with self.assertRaises(ConflictError):
            m.plan(self.runner,"migrate-pg19")
        self.app["version"] = self.meta["default_version"]
        m.write_stack(self.root,dict(self.env,IMMICH_VERSION="v4"),False)
        result = self.run_migration("migrate-pg19")
        self.assertEqual(result["postgres"],"19")
        self.assertTrue((self.db/"14.bak/PG_VERSION").exists())
        env = parse_dotenv((self.root/".env").read_text())
        self.assertEqual(env["IMMICH_POSTGRES_IMAGE"], self.meta["postgres_image"])
        self.assertEqual(env["IMMICH_VERSION"], self.app["version"])

    def test_legacy_handoff(self):
        for path in self.root.iterdir():
            path.unlink()
        for c in self.app["containers"]:
            c["restart_policy"] = "always"
        self.app["external"] = True
        old = render_dotenv({k:v for k,v in self.env.items() if not k.startswith("IMMICH_") or k=="IMMICH_VERSION"})
        with (patch.object(m,"_verify_files",return_value=(None,b"legacy",old.encode(),None)),
              patch.object(m,"DRI",self.mp),patch.object(m,"update_existing") as verify,
              patch.object(m,"install_systemd_unit") as install):
            result = self.run_migration()
        install.assert_called_once()
        verify.assert_called_with(self.runner,"immich",preview=True)
        self.assertEqual((Path(result["backup"])/"docker-compose.yml").read_bytes(), b"legacy")
        self.assertTrue((self.root/"compose.hwaccel.yaml").exists())
        self.assertIn(("systemctl","enable",m.UNIT),[c for c,_ in self.runner.calls])

    def test_migration_job_from_cli(self):
        from backend.cli import dispatch
        plan = dispatch(["immich","migration-plan"], {"action":"migrate-v4"}, self.runner)
        self.status.side_effect = [self.app, self.app, dict(self.app,version=self.meta["default_version"])]
        job = dispatch(["immich","migrate-v4"], dict(plan,confirmed=True), self.runner)
        done = dispatch(["jobs","worker",job["job_id"]], runner=self.runner)
        self.assertEqual(done["state"],"done",done.get("error"))
        self.assertNotIn(self.container_password,repr(done))
        self.assertEqual(done["result"]["postgres"],"14")

    def test_incomplete_dump_resumes_writers(self):
        self.footer = b"partial"
        with self.assertRaisesRegex(ConflictError,"SQL"):
            self.run_migration()
        self.assertEqual(self.runner.calls[-1][0][:2],("docker","start"))
        self.assertEqual(parse_dotenv((self.root/".env").read_text()), self.env)

    def test_disk_change_after_pull(self):
        other = dict(self.guard,mount=dict(uuid="swapped"))
        self.guard_mock.side_effect = [self.guard,self.guard,other]
        with self.assertRaisesRegex(ConflictError,"Zmieniono dysk"):
            self.run_migration()
        self.assertFalse(any("stop" in c for c,_ in self.runner.calls))

    def test_reject_changed_credentials_or_incomplete_cluster(self):
        self.container_password = "changed"
        with self.assertRaisesRegex(ConflictError,"logowania"):
            m.plan(self.runner,"migrate-v4")
        (self.db/"global/pg_control").unlink()
        with self.assertRaisesRegex(ConflictError,"klaster"):
            m.plan(self.runner,"migrate-v4")
        self.assertFalse(any("pull" in c or "stop" in c for c,_ in self.runner.calls))

    def test_private_export_and_confirmation(self):
        with self.assertRaises(SecurityError):
            m.migrate(self.runner,"migrate-v4",{},self.logs.append)
        with self.assertRaises(SecurityError):
            private_export(self.runner,dict(app="immich"))
        hints = public_settings(self.mp,m.inspect_data_directory(self.mp))
        self.assertTrue(hints["has_password"])
        self.assertNotIn(self.container_password,repr(hints))
        with (patch("backend.apps.manager.get_app_status",return_value=self.app),
              patch("backend.storage.guard.verify_mount_guard",return_value=self.guard)):
            files = private_export(self.runner,dict(app="immich",confirmed=True))["files"]
        self.assertIn(self.container_password,files["immich/.env"])
        self.assertNotIn(self.container_password,files["immich/ODZYSKIWANIE.txt"])

    def test_recovery_wrong_password_keeps_photos_and_database(self):
        with (patch("backend.immich.manager.verify_mount_guard",return_value=self.guard),
              patch("backend.immich.manager.verify_connection",side_effect=ConflictError("login")),
              self.assertRaisesRegex(ConflictError,"login")):
            install_immich(self.runner,recovery_mode=True,version="v3.2.2",db_password="wrong")
        calls = [c for c,_ in self.runner.calls]
        self.assertEqual(calls[-1][-3:],("rm","-f","database"))
        self.assertFalse(any("start" in c or "-v" in c or "down" in c for c in calls))
        self.assertEqual((self.library/"photo.jpg").read_bytes(),b"example")
        self.assertEqual((self.db/"PG_VERSION").read_text(),"14\n")

    def test_history_blocks_stale_app_before_service_and_pull(self):
        def handle(cmd, stdin):
            if "version-check" in cmd:
                return 0,"3.4.3\n",""
            return self.handle(cmd, stdin)
        self.runner.handler = handle
        with (patch("backend.immich.manager.verify_mount_guard",return_value=self.guard),
              self.assertRaisesRegex(ConflictError, "v3.4.3.*v3.2.2")):
            install_immich(self.runner,recovery_mode=True,version="v3.2.2")
        calls = [c for c,_ in self.runner.calls]
        self.assertEqual([c[-1] for c in calls if "pull" in c], ["database"])
        self.assertFalse(any(c[0]=="systemctl" for c in calls))
        self.assertEqual(calls[-1][-3:],("rm","-f","database"))
        self.assertEqual((self.library/"photo.jpg").read_bytes(),b"example")

    def test_auto_recovery_uses_database_instead_of_stale_env(self):
        def handle(cmd, stdin):
            if "version-check" in cmd:
                self.assertIn("default_transaction_read_only=on",cmd[-3])
                return 0,"3.4.3\n",""
            return self.handle(cmd, stdin)
        self.runner.handler = handle
        m.write_stack(self.root,dict(self.env,IMMICH_VERSION="v3.2.2"),False)
        with (patch("backend.immich.manager.verify_mount_guard",return_value=self.guard),
              patch("backend.immich.manager.install_systemd_unit"),
              patch("backend.immich.manager.get_app_status",return_value={})):
            result = install_immich(self.runner,recovery_mode=True)
        self.assertEqual(result["version"],"v3.4.3")
        self.assertEqual(parse_dotenv((self.root/".env").read_text())["IMMICH_VERSION"],"v3.4.3")
        self.assertNotIn(self.container_password,repr(self.runner.calls))

    def test_history_rejects_missing_ambiguous_or_incompatible_release(self):
        for rc, value in [(1,""), (0,""), (0,"v3"), (0,"3.2.2\n3.4.3"), (0,"4.0.1"), (0,"3.4.3;exit")]:
            with self.subTest(value=value), self.assertRaises(ConflictError):
                database_release(FakeCommandRunner(handler=lambda *_:(rc,value,"")), "v3", "14")
        runner = FakeCommandRunner(handler=lambda *_:(0,"3.4.3",""))
        self.assertEqual(database_release(runner,"v3","14"),"v3.4.3")
        with self.assertRaises(ConflictError):
            database_release(runner,"","19")

    def test_only_compatible_versions(self):
        credentials("", "owner", "albums", False)
        with self.assertRaises(ValidationError):
            credentials("", "owner", "albums", True)
        with self.assertRaises(ConflictError):
            recovered_version("v3.2.2","v4")
        self.assertEqual(recovered_version("v3.2.2","v3"),"v3.2.2")
        releases = [dict(tag_name=t) for t in ("v4.0.1","v3.2.4","v3.2.11","v3.3.0-beta")]
        with patch("urllib.request.urlopen",return_value=BytesIO(json.dumps(releases).encode())):
            self.assertEqual(same_series("v3.2.2")["latest"],"v3.2.11")
