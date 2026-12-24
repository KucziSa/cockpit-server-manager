"""Exercise the same update job as the UI without invoking Docker or apt."""
from pathlib import Path
import tempfile
import json
import unittest
from unittest.mock import patch
import os

from backend.apps import existing
from backend.cli import dispatch
from backend.core.errors import AppError, ConflictError
from backend.docker.manager import ensure_docker
from tests.helpers import FakeCommandRunner


class ExistingUpdates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.enterContext(patch.dict(os.environ, SERVER_MANAGER_STATE_DIR=str(self.root/"state"),
                                     SERVER_MANAGER_BACKUP_DIR=str(self.root/"backup")))
        self.guard = self.enterContext(patch.object(existing, "verify_mount_guard", return_value={"mount_point":str(self.root)}))

    def stack(self, app, running=True):
        self.services = {}
        self.config = {"name":app, "services":{}}
        for key in existing.TARGETS[app].keys() | existing.DEPENDENCIES[app]:
            tag = existing.TARGETS[app].get(key, "dependency")
            self.services[key] = dict(id=key, running=running, name=key, restart_policy="always", volumes=[])
            self.config["services"][key] = dict(container_name=key, restart="always", image=tag, volumes=[])
        key = next(iter(existing.TARGETS[app]))
        for name in existing.DATA[app]:
            path = (self.root/app/name)
            path.mkdir(parents=True, exist_ok=True)
            self.services[key]["volumes"].append(dict(type="bind", source=str(path), destination="/"+name))
            self.config["services"][key]["volumes"].append(dict(type="bind", source=str(path), target="/"+name))
        self.files = (self.root,b"name: test",b"PASSWORD=private-example",self.services)
        self.read = self.enterContext(patch.object(existing,"_verify_files",return_value=self.files))
        self.enterContext(patch.object(existing,"list_containers",return_value={"groups":{app:[]}}))
        self.runner = FakeCommandRunner(handler=lambda cmd,_: (0,json.dumps(self.config) if "config" in cmd else "",""))

    def test_running_worker_recreates_only_app_and_never_prunes(self):
        self.stack("immich")
        job = dispatch(["immich","update"],dict(existing=True,confirmed=True),self.runner)
        done = dispatch(["jobs","worker",job["job_id"]],runner=self.runner)
        self.assertEqual(done["state"], "done", done.get("error"))
        up = next(cmd for cmd,_ in self.runner.calls if "up" in cmd)
        self.assertIn("--no-deps",up)
        self.assertEqual(up[-2:], ("immich-server","immich-machine-learning"))
        self.assertFalse(any(x in cmd for cmd,_ in self.runner.calls for x in ("database","prune","down","--remove-orphans")))
        self.assertNotIn("private-example",str(done)+repr(self.runner.calls))
        self.assertEqual(self.guard.call_count,2)
        self.assertEqual(next((self.root/"backup").rglob(".env")).stat().st_mode & 0o777,0o600)

    def test_stopped_seafile_only_pulls(self):
        self.stack("seafile",False)
        existing.update_existing(self.runner,"seafile")
        pull = next(cmd for cmd,_ in self.runner.calls if "pull" in cmd)
        self.assertEqual(pull[-2:],("seafile","onlyoffice"))
        self.assertFalse(any("up" in cmd for cmd,_ in self.runner.calls))

    def test_preview_is_read_only(self):
        self.stack("immich")
        dispatch(["immich","verify-update"],{},self.runner)
        self.assertTrue(all("config" in cmd for cmd,_ in self.runner.calls))
        self.assertFalse((self.root/"backup").exists())

    def test_drift_after_pull_prevents_recreation(self):
        self.stack("immich")
        self.read.side_effect = [self.files, (*self.files[:2],b"changed",self.services)]
        with self.assertRaises(ConflictError):
            existing.update_existing(self.runner,"immich")
        self.assertFalse(any("up" in cmd for cmd,_ in self.runner.calls))

    def test_unexpected_bind_blocks_pull(self):
        self.stack("seafile")
        self.config["services"]["seafile"]["volumes"][0]["source"] = "/other"
        with self.assertRaises(ConflictError):
            existing.update_existing(self.runner,"seafile")
        self.assertFalse(any("pull" in cmd for cmd,_ in self.runner.calls))

    def test_install_missing_engine_or_keep_existing(self):
        ready = dict(installed=True, running=True, compose_v2=True, compose_version="test")
        with (patch("backend.docker.manager.get_docker_status",side_effect=[{"installed":False},ready]),
              patch("backend.docker.manager.install_docker",return_value=ready) as install):
            ensure_docker(FakeCommandRunner(),lambda _:None)
            ensure_docker(FakeCommandRunner(),lambda _:None)
            install.assert_called_once()

    def test_install_missing_compose_only(self):
        runner=FakeCommandRunner(handler=lambda cmd,_: (0,"installed",""))
        with patch("backend.docker.manager.get_docker_status",side_effect=[
                dict(installed=True,compose_v2=False),
                dict(installed=True,running=True,compose_v2=True,compose_version="v5")]):
            ensure_docker(runner,lambda _:None)
        self.assertIn(("apt-get","install","-y","--no-remove","docker-compose-plugin"),[c for c,_ in runner.calls])

    def test_guard_failure_prevents_docker_installation(self):
        runner=FakeCommandRunner()
        with patch("backend.cli.verify_mount_guard",side_effect=AppError("disk")), patch("backend.cli.ensure_docker") as ensure:
            job=dispatch(["seafile","install"],{},runner)
            done=dispatch(["jobs","worker",job["job_id"]],runner=runner)
            self.assertEqual(done["state"],"error")
            ensure.assert_not_called()

    def test_clean_debian_requests_stable_compose_plugin_via_apt(self):
        from backend.docker.manager import install_docker
        def handler(cmd, _):
            if cmd[0] == "curl":
                return 0,"-----BEGIN PGP PUBLIC KEY BLOCK-----\nfixture",""
            if cmd[0] == "dpkg":
                return 0,"amd64",""
            return 0,"",""
        runner=FakeCommandRunner(handler=handler)
        with (patch("backend.docker.manager.atomic_write_text") as write,
              patch("backend.docker.manager._detect_debian_codename",return_value="trixie"),
              patch("backend.docker.manager.Path",side_effect=lambda path:self.root/path.lstrip("/"))):
            install_docker(runner)
        self.assertIn("Components: stable",write.call_args.args[1])
        packages=next(cmd for cmd,_ in runner.calls if "docker-ce" in cmd)
        self.assertIn("docker-compose-plugin",packages)
        self.assertIn("--no-remove",packages)
