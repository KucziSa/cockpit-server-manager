"""Simulate Linux service actions while exercising the real workers, files, ZIP and Compose CLI."""
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.cli import dispatch
from backend.core.config import default_config, save_config
from backend.core.files import parse_dotenv
from backend.apps.manager import install_systemd_unit
from backend.core.bundle import generate
from tests.helpers import FakeCommandRunner

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    mp = root / "data"
    mp.mkdir()
    os.environ.update(SERVER_MANAGER_CONFIG_DIR=str(root/"config"), SERVER_MANAGER_STATE_DIR=str(root/"state"),
                      SERVER_MANAGER_BACKUP_DIR=str(root/"backups"))
    cfg = default_config()
    cfg["storage"].update(mount_point=str(mp), expected_uuid="archive01")
    save_config(cfg)
    admin = "Example$Only #123"
    host = "nas.local"
    exported = generate(dict(public_host=host,email="test@example.net",password=admin,mount=str(mp),
                             immich_port=2383,port=8181))["files"]
    js = """import {zipFiles} from './cockpit/components/zip.js';
    import fs from 'node:fs';
    process.stdout.write(new Uint8Array(await zipFiles(JSON.parse(fs.readFileSync(0,'utf8'))).arrayBuffer()));"""
    zipdata = subprocess.check_output(["node","--input-type=module","-e",js],input=json.dumps(exported).encode())
    with ZipFile(BytesIO(zipdata)) as z:
        assert z.testzip() is None
        assert {k:z.read(k).decode() for k in z.namelist()} == exported
    print("PASS ZIP",len(exported),"files")
    def handle(cmd, _):
        if cmd[:4] == ("docker","exec","immich_postgres","sh"):
            return 0,"140012",""
        if cmd == ("docker","compose","version"):
            return 0,"Docker Compose version v5.0.0",""
        if cmd[:3] == ("systemctl","show","docker.service"):
            return 0,"ActiveState=active",""
        if cmd[0] == "findmnt":
            system = cmd[-1]=="/"
            return 0,json.dumps({"filesystems":[dict(target=cmd[-1],source="/dev/sda1" if system else "/dev/sdb1",
                         fstype="ext4",uuid="system" if system else "archive01",options="rw")]}),""
        if cmd[:2] == ("docker","compose") and "config" in cmd:
            subprocess.run(cmd, check=True)
        if cmd == ("systemctl","start","server-manager-seafile.service"):
            path = mp / "seafile/data/seafile/conf/seahub_settings.py"
            assert not path.exists()
            path.parent.mkdir(parents=True)
            path.write_text("GENERATED = True\n")
        return 0,"",""
    fake = FakeCommandRunner(handler=handle)
    def unit(*args,**kw):
        return install_systemd_unit(*args,systemd_dir=root,**kw)
    for name in ("immich","seafile"):
        payload = dict(port=2383,hwaccel="none") if name=="immich" else dict(
            port=8181,admin_email="test@example.net",admin_password=admin,public_host=host)
        payload["autostart"] = False
        with (patch(f"backend.{name}.manager.install_systemd_unit",side_effect=unit),
              patch("backend.immich.manager.check_latest_immich_version",return_value={"latest":"v4.0.1"}),
              patch("backend.seafile.manager._install_nginx_site")):
            job = dispatch([name,"install"],payload,fake)
            done = dispatch(["jobs","worker",job["job_id"]],runner=fake)
        assert done["state"] == "done", done.get("error")
        assert admin not in str(done) and admin not in repr(fake.calls)
        assert not list((root/"state/jobs").glob("*.payload.json"))
        stack = root / "config/stacks" / name
        assert (stack/"compose.yaml").read_text()==exported[name+"/compose.yaml"]
        env = parse_dotenv((stack/".env").read_text())
        other = parse_dotenv(exported[name+"/.env"])
        assert env.keys()==other.keys()
        for key in env:
            if "PASSWORD" not in key and "JWT" not in key:
                assert env[key]==other[key],key
        assert (mp/".server-manager/secrets"/(name+".env")).read_bytes()==(stack/".env").read_bytes()
        assert "storage verify-guard --app "+name in (root/("server-manager-"+name+".service")).read_text()
        assert ("systemctl","disable","server-manager-"+name+".service") in [c for c,_ in fake.calls]
        print("PASS install worker + Compose",name)
    seahub = (mp/"seafile/data/seafile/conf/seahub_settings.py").read_text()
    assert "GENERATED = True" in seahub and env["ONLYOFFICE_JWT"] in seahub
    assert env["SEAFILE_ADMIN_PASSWORD"] == admin

    # Simulate reinstalling the OS with only the library and PostgreSQL on disk.
    from backend.immich.migration import compose, write_stack, load_immich_versions
    (root/"config/stacks/immich").rename(root/"previous-stack")
    (mp/".server-manager").rename(root/"previous-manifest")
    save_config(cfg)
    (mp/"immich/library/example.jpg").write_bytes(b"photo")
    db = mp/"immich/postgres"
    (db/"base").mkdir()
    (db/"global").mkdir()
    (db/"global/pg_control").write_bytes(b"example")
    (db/"PG_VERSION").write_text("14\n")
    secret = "sampleOnly"
    payload = dict(version="v3.2.2",recovery_mode=True,hwaccel="none",db_username="previous",
                   db_name="albums",db_password=secret)
    with patch("backend.immich.manager.install_systemd_unit",side_effect=unit):
        job = dispatch(["immich","install"],payload,fake)
        done = dispatch(["jobs","worker",job["job_id"]],runner=fake)
    assert done["state"] == "done", done.get("error")
    assert secret not in str(done) and secret not in repr(fake.calls)
    assert not list((root/"state/jobs").glob("*.payload.json"))
    stack = root/"config/stacks/immich"
    env = parse_dotenv((stack/".env").read_text())
    assert env["DB_USERNAME"] == "previous" and env["DB_DATABASE_NAME"] == "albums"
    assert env["DB_PASSWORD"] == secret and env["IMMICH_VERSION"] == "v3.2.2"
    assert (stack/".env").stat().st_mode & 0o777 == 0o600
    assert (mp/".server-manager/secrets/immich.env").read_bytes() == (stack/".env").read_bytes()
    meta = load_immich_versions()
    assert env["IMMICH_POSTGRES_IMAGE"] == meta["legacy_postgres_image"]
    print("PASS Immich recovery worker without .env, manifest or Compose")
    for image in (meta["legacy_postgres_image"],meta["postgres_image"]+"-upgrade",meta["postgres_image"]):
        candidate = root/"target"
        write_stack(candidate,dict(env,IMMICH_VERSION=meta["default_version"],IMMICH_POSTGRES_IMAGE=image),True)
        compiled = json.loads(subprocess.check_output([*compose(candidate,True),"config","--format","json"]))
        services = compiled["services"]
        assert services["database"]["image"] == image
        assert services["database"]["environment"]["POSTGRES_PASSWORD"] == secret
        assert services["immich-server"]["image"].endswith(":"+meta["default_version"])
        assert any(v["source"]==str(db) for v in services["database"]["volumes"])
        assert all(service["restart"]=="no" for service in services.values())
    print("PASS v4 Compose + PostgreSQL 14, 19-upgrade, 19")
