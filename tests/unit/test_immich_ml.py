import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.cli import dispatch
from backend.core.errors import ConflictError, ValidationError
from backend.immich import ml
from backend.immich.migration import SERVICES, write_stack
from tests.helpers import FakeCommandRunner


class MachineLearningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.enterContext(patch.dict(os.environ, SERVER_MANAGER_CONFIG_DIR=str(base / "config"),
                                    SERVER_MANAGER_STATE_DIR=str(base / "state"),
                                    SERVER_MANAGER_BACKUP_DIR=str(base / "backups")))
        self.root = ml.stack_dir_for("immich")
        self.mp = base / "data"
        self.copy = ml.portable_dir(self.mp) / "stacks/immich-compose.yaml"
        self.copy.parent.mkdir(parents=True)
        self.path = write_stack(self.root, {"IMMICH_VERSION": "v4.0.1", "DB_PASSWORD": "fake-secret"}, True)[0]
        self.fixed = self.path.read_text()
        self.legacy = self.fixed
        for port in ("2283", "3003"):
            self.legacy = self.legacy.replace(f'    environment:\n      IMMICH_PORT: "{port}"\n', '')
        self.assertTrue(ml.is_legacy_compose(self.legacy.encode()))
        self.path.write_text(self.legacy)
        self.copy.write_text(self.legacy)
        containers = [dict(compose_service=k, name=v, managed=True, id=v, compose_project="immich",
                           compose_working_dir=str(self.root), image=f"ghcr.io/immich-app/{k}:v4.0.1")
                      for k, v in SERVICES.items()]
        self.app = dict(external=False, containers=containers, unit_loaded=True, runtime_state="running",
                        compose_dir=str(self.root))
        self.enterContext(patch.object(ml, "get_app_status", return_value=self.app))
        self.guard = dict(mount_point=str(self.mp), mount=dict(uuid="disk"))
        self.enterContext(patch.object(ml, "verify_mount_guard", return_value=self.guard))
        self.payload = dict(confirmed=True, uuid="disk")
        self.runner = FakeCommandRunner(handler=self.handle)
        self.logs = []
        self.pings = [1, 0]

    def handle(self, cmd, _):
        if cmd[:2] == ("docker", "exec"):
            self.assertEqual(cmd[2], "immich_server")
            self.assertIn("http://immich-machine-learning:3003/ping", cmd[-1])
            return self.pings.pop(0), "", ""
        if "inspect" in cmd:
            return 0, "sha256:example", ""
        return 0, "", ""

    def repair(self):
        return ml.repair_ml(self.runner, self.payload, self.logs.append)

    def test_worker_updates_only_ml_and_keeps_recovery_copy(self):
        env = (self.root / ".env").read_bytes()
        job = dispatch(["immich", "repair-ml"], self.payload, self.runner)
        done = dispatch(["jobs", "worker", job["job_id"]], runner=self.runner)
        self.assertEqual(done["state"], "done", done.get("error"))
        self.assertEqual(self.path.read_text(), self.fixed)
        self.assertEqual(self.copy.read_text(), self.fixed)
        self.assertEqual((self.root / ".env").read_bytes(), env)
        self.assertNotIn("fake-secret", str(done))
        up, = [c for c, _ in self.runner.calls if "up" in c]
        self.assertEqual(up[-1], ml.ML)
        self.assertIn("--no-deps", up)
        self.assertIn("never", up)
        self.assertIn(str(self.root / "compose.hwaccel.yaml"), up)
        self.assertFalse(any("down" in c or (c[0] == "systemctl" and c[1] != "show")
                             for c, _ in self.runner.calls))

    def test_healthy_does_not_restart(self):
        self.pings = [0]
        self.assertFalse(self.repair()["changed"])
        self.assertFalse(any("up" in c for c, _ in self.runner.calls))

    def test_failed_probe_rolls_back(self):
        self.pings = [1, 1]
        with self.assertRaises(ConflictError):
            self.repair()
        self.assertEqual(self.path.read_text(), self.legacy)
        self.assertEqual(self.copy.read_text(), self.legacy)
        self.assertEqual(sum("up" in c for c, _ in self.runner.calls), 2)

    def test_requires_confirmation_original_disk_and_managed_template(self):
        with self.assertRaises(ValidationError):
            dispatch(["immich", "repair-ml"], {}, self.runner)
        self.guard["mount"]["uuid"] = "other"
        with self.assertRaises(ConflictError):
            self.repair()
        self.guard["mount"]["uuid"] = "disk"
        self.app["external"] = True
        with self.assertRaises(ConflictError):
            self.repair()
        self.app["external"] = False
        self.path.write_text(self.legacy + "# custom\n")
        with self.assertRaises(ConflictError):
            self.repair()
        self.assertFalse(any("up" in c for c, _ in self.runner.calls))
