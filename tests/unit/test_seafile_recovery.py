"""Legacy recovery with no portable Seafile manifest or saved Compose file."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.core.errors import AppError, ConflictError
from backend.core.files import parse_dotenv
from backend.seafile import manager
from backend.seafile.recovery import REQUIRED, inspect_recovery, public_recovery
from backend.storage.manager import inspect_data_directory
from tests.helpers import FakeCommandRunner


class LegacySeafile(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.enterContext(patch.dict(os.environ, SERVER_MANAGER_CONFIG_DIR=str(self.root/"cfg"),
            SERVER_MANAGER_STATE_DIR=str(self.root/"state"), SERVER_MANAGER_BACKUP_DIR=str(self.root/"backup")))
        self.disk = self.root/"archive"
        self.data = self.disk/"seafile"
        self.saved = self.disk/".server-manager"
        self.saved.mkdir(parents=True)
        self.manifest = self.saved/"manifest.json"
        self.manifest.write_text(json.dumps({"apps":{"seafile":{"version":"","onlyoffice_version":""}}}))
        for path in ["mysql/mysql/user","mysql/ccnet_db/t","mysql/seafile_db/t","mysql/seahub_db/t",
                     "mysql/ibdata1","onlyoffice/postgres/base/1","onlyoffice/postgres/global/pg_control",
                     "data/seafile/seafile-data/doc","data/seafile/conf/seahub_settings.py"]:
            self.write(path, "example")
        self.write("mysql/mysql_upgrade_info","10.11.19-MariaDB")
        self.write("onlyoffice/postgres/PG_VERSION","15")
        self.sf = self.write("data/seafile/logs/seahub.log",'  File "/opt/seafile/seafile-server-13.0.32/seahub/file.py"')
        self.oo = self.write("onlyoffice/logs/documentserver/docservice/out.log","Version: 8.1.0. Build: 169")
        self.meta = manager.load_seafile_versions()
        self.versions = dict(seafile_version="13.0.32",onlyoffice_version="8.1.0.1")
        self.runner = FakeCommandRunner()
        self.guard = self.enterContext(patch.object(manager,"verify_mount_guard",return_value={"mount_point":str(self.disk)}))
        self.enterContext(patch.object(manager,"_install_nginx_site"))
        self.enterContext(patch.object(manager,"install_systemd_unit"))
        self.enterContext(patch.object(manager,"get_app_status",return_value={}))
        self.env = {name:"testValueOnly"+str(i) for i,name in enumerate(REQUIRED)}

    def write(self,path,value):
        f = self.data/path
        f.parent.mkdir(parents=True,exist_ok=True)
        f.write_text(value)
        return f

    def inspect(self):
        return inspect_recovery(self.disk,inspect_data_directory(self.disk),self.meta)

    def install(self,versions,env):
        return manager.install_seafile(self.runner,recovery_mode=True,recovery_versions=versions,
            secrets_override=env,public_host="nas.local")

    def test_monitor_may_contain_previous_release(self):
        self.write("data/seafile/logs/seafile-monitor.log",
                             '  File "/opt/seafile/seafile-server-13.0.28/seahub/file.py"')
        self.assertEqual(self.inspect()["seafile_version"],"13.0.32")
        self.sf.unlink()
        self.assertEqual(self.inspect()["seafile_version"],"13.0.28")

    def test_exact_images_and_private_config(self):
        self.assertEqual(self.inspect(),dict(self.versions,legacy=True,missing=list(REQUIRED)))
        result = self.install(self.versions,self.env)
        values = parse_dotenv((self.saved/"secrets/seafile.env").read_text())
        self.assertEqual(values["SEAFILE_IMAGE"],"seafileltd/seafile-mc:13.0.32")
        self.assertEqual(values["ONLYOFFICE_IMAGE"],"onlyoffice/documentserver:8.1.0.1")
        self.assertEqual(self.inspect()["missing"],[])
        self.assertFalse(self.inspect()["legacy"])
        self.assertNotIn("testValueOnly",repr((result,self.inspect(),self.runner.calls)))
        self.assertEqual((self.data/"data/seafile/seafile-data/doc").read_text(),"example")

    def test_requires_confirmation_and_all_missing_values(self):
        for version in [None,dict(self.versions,seafile_version="13.0.12")]:
            with self.assertRaises(ConflictError):
                self.install(version,self.env)
        with self.assertRaisesRegex(AppError,"MYSQL_PASSWORD.*ONLYOFFICE_DB_PASSWORD"):
            self.install(self.versions,{})
        self.assertFalse((self.root/"cfg/stacks/seafile").exists())
        self.assertFalse(any("pull" in cmd for cmd,_ in self.runner.calls))

    def test_unknown_office_build(self):
        for text in ("Version: 8.1.0. Build: 123","Version: 9.0.1. Build: 1"):
            self.oo.write_text(text)
            with self.assertRaises(ConflictError):
                self.inspect()

    def test_only_undetected_versions_may_be_filled_manually(self):
        self.oo.unlink()
        self.assertEqual(self.inspect()["onlyoffice_version"],"")
        self.assertEqual(self.inspect()["seafile_version"],"13.0.32")
        for value in ("", "latest", "8.3.3;exit", "9.0.0"):
            with self.assertRaises(ConflictError):
                self.install(dict(self.versions,onlyoffice_version=value),self.env)
        self.sf.unlink()
        self.assertEqual(self.inspect()["seafile_version"],"")
        self.assertEqual(self.install(self.versions,self.env)["version"],"13.0.32")

    def test_saved_env_recovers_tags_when_logs_are_missing(self):
        self.sf.unlink()
        self.oo.unlink()
        (self.saved/"secrets").mkdir()
        (self.saved/"secrets/seafile.env").write_text(
            "SEAFILE_IMAGE=seafileltd/seafile-mc:13.0.28\nONLYOFFICE_IMAGE=onlyoffice/documentserver:8.3.3\n")
        self.assertEqual(self.inspect()["seafile_version"],"13.0.28")
        self.assertEqual(self.inspect()["onlyoffice_version"],"8.3.3")

    def test_refuse_downgrade_and_changed_layout(self):
        self.manifest.write_text(json.dumps({"apps":{"seafile":{"version":"13.0.12","onlyoffice_version":"8.1.0.1"}}}))
        with self.assertRaisesRegex(ConflictError,"Cofnięcie"):
            self.inspect()
        self.manifest.unlink()
        (self.data/"onlyoffice/postgres/global/pg_control").unlink()
        with self.assertRaisesRegex(ConflictError,"pg_control"):
            self.inspect()

    def test_wrong_database_and_symlink(self):
        self.write("onlyoffice/postgres/PG_VERSION","14")
        with self.assertRaisesRegex(ConflictError,"PostgreSQL"):
            self.inspect()
        self.write("onlyoffice/postgres/PG_VERSION","15")
        self.sf.unlink()
        self.sf.symlink_to(self.oo)
        hints = public_recovery(self.disk,inspect_data_directory(self.disk),self.meta)
        self.assertIn("error",hints)
        self.assertNotIn("Build",str(hints))
