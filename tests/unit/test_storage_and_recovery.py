"""Unit tests for storage detection, Mount Guard, non-destructive mount, formatting gates, and recovery."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest

from tests.helpers import FakeCommandRunner
from backend.core.config import save_config, default_config
from backend.core.errors import ConflictError, MountGuardError, SecurityError
from backend.storage.detector import detect_storage
from backend.storage.guard import verify_mount_guard
from backend.storage.manager import mount_existing_partition, prepare_new_disk, unmount_partition
from backend.storage.recovery import analyze_recovery_state


SAMPLE_LSBLK = {
    "blockdevices": [
        {
            "name": "nvme0n1",
            "path": "/dev/nvme0n1",
            "type": "disk",
            "size": 256000000000,
            "model": "Samsung NVMe",
            "serial": "SYS123",
            "tran": "nvme",
            "children": [
                {
                    "name": "nvme0n1p1",
                    "path": "/dev/nvme0n1p1",
                    "pkname": "nvme0n1",
                    "type": "part",
                    "size": 250000000000,
                    "fstype": "ext4",
                    "uuid": "11111111-1111-1111-1111-111111111111",
                    "mountpoint": "/",
                    "mountpoints": ["/"],
                }
            ],
        },
        {
            "name": "sdc",
            "path": "/dev/sdc",
            "type": "disk",
            "size": 2000000000000,
            "model": "WD Red 2TB",
            "serial": "DATA999",
            "tran": "sata",
            "children": [
                {
                    "name": "sdc1",
                    "path": "/dev/sdc1",
                    "pkname": "sdc",
                    "type": "part",
                    "size": 2000000000000,
                    "fstype": "ext4",
                    "uuid": "22222222-2222-2222-2222-222222222222",
                    "partuuid": "aaaa-bbbb",
                    "label": "archive",
                    "mountpoint": None,
                    "mountpoints": [None],
                },
                {
                    "name": "sdc2",
                    "path": "/dev/sdc2",
                    "pkname": "sdc",
                    "type": "part",
                    "size": 10000000000,
                    "fstype": None,
                    "uuid": None,
                    "mountpoint": None,
                    "mountpoints": [None],
                },
            ],
        },
    ]
}


class StorageSafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        os.environ["SERVER_MANAGER_CONFIG_DIR"] = str(self.root / "etc")
        os.environ["SERVER_MANAGER_STATE_DIR"] = str(self.root / "state")
        os.environ["SERVER_MANAGER_BACKUP_DIR"] = str(self.root / "backups")
        self.archive = self.root / "archive"
        self.archive.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_detect_storage_identifies_system_disk_and_unknown_fs(self) -> None:
        def handler(cmd, _):
            if cmd[0] == "lsblk":
                return 0, json.dumps(SAMPLE_LSBLK), ""
            if cmd[0] == "smartctl":
                return 0, json.dumps({"smart_status": {"passed": True}, "temperature": {"current": 34}}), ""
            return 0, "", ""

        runner = FakeCommandRunner(handler=handler)
        result = detect_storage(runner, fstab_path=self.root / "fstab")
        self.assertEqual(result["system_disks"], ["/dev/nvme0n1"])
        sys_disk = next(d for d in result["disks"] if d["path"] == "/dev/nvme0n1")
        data_disk = next(d for d in result["disks"] if d["path"] == "/dev/sdc")
        self.assertTrue(sys_disk["is_system_disk"])
        self.assertFalse(data_disk["is_system_disk"])
        self.assertEqual(data_disk["smart"]["status"], "OK")
        unknown_part = next(p for p in result["partitions"] if p["path"] == "/dev/sdc2")
        self.assertTrue(unknown_part["unknown_fs_warning"])

    def test_mount_guard_blocks_unmounted_directory_on_root_disk(self) -> None:
        cfg = default_config()
        cfg["storage"]["mount_point"] = str(self.archive)
        cfg["storage"]["expected_uuid"] = "22222222-2222-2222-2222-222222222222"
        save_config(cfg)

        def handler(cmd, _):
            if cmd[0] == "findmnt":
                # Simulate /srv/archive being just a plain folder on '/'
                return 0, json.dumps({"filesystems": [{"target": "/", "source": "/dev/nvme0n1p1", "fstype": "ext4", "uuid": "1111"}]}), ""
            return 0, "", ""

        runner = FakeCommandRunner(handler=handler)
        with self.assertRaises(MountGuardError) as ctx:
            verify_mount_guard(runner, app="immich", mount_point=self.archive)
        self.assertIn("NIE jest rzeczywistym punktem montowania", ctx.exception.message)

    def test_mount_guard_blocks_wrong_uuid_and_incompatible_fs(self) -> None:
        cfg = default_config()
        cfg["storage"]["mount_point"] = str(self.archive)
        cfg["storage"]["expected_uuid"] = "22222222-2222-2222-2222-222222222222"
        save_config(cfg)

        def handler(cmd, _):
            if cmd[0] == "findmnt":
                target = cmd[-1]
                if target == "/":
                    return 0, json.dumps({"filesystems": [{"target": "/", "source": "/dev/nvme0n1p1", "fstype": "ext4"}]}), ""
                return 0, json.dumps({
                    "filesystems": [{
                        "target": str(self.archive),
                        "source": "/dev/sdd1",
                        "fstype": "exfat",
                        "uuid": "99999999-9999-9999-9999-999999999999",
                        "options": "rw",
                    }]
                }), ""
            return 0, "", ""

        runner = FakeCommandRunner(handler=handler)
        report = verify_mount_guard(runner, app="seafile", mount_point=self.archive, raise_on_error=False)
        self.assertFalse(report["ok"])
        self.assertTrue(any("Niezgodny UUID" in e for e in report["errors"]))
        self.assertTrue(any("exfat" in e for e in report["errors"]))

    def test_mount_existing_partition_by_uuid_never_formats_and_backs_up_fstab(self) -> None:
        fstab = self.root / "fstab"
        fstab.write_text("# original fstab\nUUID=1111 / ext4 defaults 0 1\n", encoding="utf-8")
        mounted = {"done": False}

        def handler(cmd, _):
            if cmd[0] == "lsblk":
                return 0, json.dumps(SAMPLE_LSBLK), ""
            if cmd[0] == "mount":
                mounted["done"] = True
                return 0, "", ""
            if cmd[0] == "findmnt":
                if mounted["done"]:
                    return 0, json.dumps({
                        "filesystems": [{
                            "target": str(self.archive),
                            "source": "/dev/sdc1",
                            "fstype": "ext4",
                            "uuid": "22222222-2222-2222-2222-222222222222",
                            "label": "archive",
                            "options": "rw",
                        }]
                    }), ""
                return 0, json.dumps({"filesystems": [{"target": "/", "source": "/dev/nvme0n1p1", "fstype": "ext4"}]}), ""
            return 0, "", ""

        runner = FakeCommandRunner(handler=handler)
        res = mount_existing_partition(runner, device_path="/dev/sdc1", mount_point=str(self.archive), fstab_path=fstab)
        self.assertTrue(res["mounted"])
        self.assertEqual(res["label"], "archive")
        self.assertIn("UUID=22222222-2222-2222-2222-222222222222", fstab.read_text(encoding="utf-8"))
        self.assertIsNotNone(res["fstab_backup"])
        # Ensure NO destructive commands were ever invoked
        invoked_bins = {c[0][0] for c in runner.calls}
        self.assertFalse(invoked_bins & {"mkfs.ext4", "mkfs.xfs", "mkfs.btrfs", "wipefs", "parted", "dd"})

    def test_mount_blocks_when_target_directory_not_empty(self) -> None:
        (self.archive / "accidental-file.txt").write_text("data", encoding="utf-8")

        def handler(cmd, _):
            if cmd[0] == "lsblk":
                return 0, json.dumps(SAMPLE_LSBLK), ""
            if cmd[0] == "findmnt":
                return 0, json.dumps({"filesystems": [{"target": "/", "source": "/dev/nvme0n1p1", "fstype": "ext4"}]}), ""
            return 0, "", ""

        runner = FakeCommandRunner(handler=handler)
        with self.assertRaises(ConflictError):
            mount_existing_partition(runner, device_path="/dev/sdc1", mount_point=str(self.archive), fstab_path=self.root / "fstab")

    def test_unmount_blocked_when_docker_containers_use_archive(self) -> None:
        def handler(cmd, _):
            if cmd[:2] == ("docker", "ps"):
                return 0, "abc123\n", ""
            if cmd[:2] == ("docker", "inspect"):
                return 0, json.dumps([{"Name": "/immich_server", "Mounts": [{"Source": str(self.archive / "immich" / "library")}]}]), ""
            return 0, "", ""

        runner = FakeCommandRunner(handler=handler)
        with self.assertRaises(ConflictError) as ctx:
            unmount_partition(runner, mount_point=str(self.archive))
        self.assertIn("immich_server", ctx.exception.message)

    def test_prepare_disk_blocks_system_disk_and_missing_confirmation(self) -> None:
        runner = FakeCommandRunner(handler=lambda cmd, _: (0, json.dumps(SAMPLE_LSBLK), "") if cmd[0] == "lsblk" else (0, "", ""))
        # Missing typed confirmation
        with self.assertRaises(SecurityError):
            prepare_new_disk(runner, device_path="/dev/sdc", confirm_device="/dev/wrong", acknowledge_data_loss=True)
        # System disk blocked even with exact confirmation!
        with self.assertRaises(SecurityError):
            prepare_new_disk(runner, device_path="/dev/nvme0n1", confirm_device="/dev/nvme0n1", acknowledge_data_loss=True)

    def test_recovery_detects_pg_mariadb_versions_and_missing_secrets(self) -> None:
        (self.archive / "immich" / "library").mkdir(parents=True)
        (self.archive / "immich" / "library" / "photo.jpg").write_bytes(b"img")
        (self.archive / "immich" / "postgres").mkdir(parents=True)
        (self.archive / "immich" / "postgres" / "PG_VERSION").write_text("14\n", encoding="utf-8")
        (self.archive / "seafile" / "data").mkdir(parents=True)
        (self.archive / "seafile" / "data" / "repo").write_text("x", encoding="utf-8")
        (self.archive / "seafile" / "mysql").mkdir(parents=True)
        (self.archive / "seafile" / "mysql" / "mariadb_upgrade_info").write_text("10.11.8-MariaDB\n", encoding="utf-8")

        cfg = default_config()
        cfg["storage"]["mount_point"] = str(self.archive)
        cfg["storage"]["expected_uuid"] = "22222222-2222-2222-2222-222222222222"
        save_config(cfg)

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
            return 0, "", ""

        runner = FakeCommandRunner(handler=handler)
        plan = analyze_recovery_state(runner, mount_point=self.archive)
        self.assertTrue(plan["ready"])
        self.assertTrue(plan["apps"]["immich"]["data_found"])
        self.assertEqual(plan["apps"]["immich"]["detected_pg_version"], "14")
        # Without preserved secrets, auto-recovery MUST pause and list missing secrets
        self.assertFalse(plan["apps"]["immich"]["can_auto_recover"])
        self.assertTrue(plan["apps"]["immich"]["missing_requirements"])
        self.assertEqual(plan["apps"]["seafile"]["detected_mariadb_version"], "10.11.8-MariaDB")


if __name__ == "__main__":
    unittest.main()
