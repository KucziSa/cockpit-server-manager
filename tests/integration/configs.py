"""Validate the exported files with Compose and nginx, without starting services."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.core.bundle import generate, create_files
from backend.core.files import parse_dotenv

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    password = "Test $special#'123"
    files = generate(dict(public_host="192.168.10.11", email="test@example.org", password=password, mount="/srv/test-disk",
                          port=8181, immich_port=2383))["files"]
    create_files(root, files)
    for name in ("immich", "seafile"):
        work = root / name
        env = parse_dotenv(files[name + "/.env"])
        cmd = ["docker", "compose", "config", "--format", "json"]
        resolved = json.loads(subprocess.check_output(cmd, cwd=work))
        services = resolved["services"]
        for svc in services.values():
            assert svc["restart"] == "no" and svc["image"] and "CHANGE_ME" not in str(svc)
            for vol in svc.get("volumes", []):
                if vol["type"] == "bind" and vol["source"] != "/etc/localtime":
                    assert vol["source"].startswith("/srv/test-disk/" + name + "/")
        if name == "immich":
            assert len(services) == 4
            server = services["immich-server"]
            assert str(server["ports"][0]["published"]) == "2383"
            assert server["ports"][0]["target"] == 2283
            assert server["environment"]["IMMICH_PORT"] == "2283"
            ml = services["immich-machine-learning"]
            assert ml["environment"]["IMMICH_PORT"] == "3003" and not ml.get("ports")
            assert {v["target"] for v in server["volumes"]} >= {"/data", "/cache"}
            assert server["environment"]["DB_PASSWORD"] == services["database"]["environment"]["POSTGRES_PASSWORD"]
            assert "postgres:19-" in services["database"]["image"]
        else:
            assert len(services) == 6
            assert "192.168.10.11" not in services["seafile"]["extra_hosts"]
            assert services["seafile"]["environment"]["SEAFILE_SERVER_HOSTNAME"] == "192.168.10.11:8181"
            assert "X-Forwarded-Host $http_host/onlyoffice;" in files["nginx/server-manager-seafile.conf"]
            assert 'proxy_set_header X-Forwarded-Prefix "";' in files["nginx/server-manager-seafile.conf"]
            callback = files["nginx/server-manager-seafile.conf"].split("location = /onlyoffice/editor-callback/ {", 1)[1].split("}", 1)[0]
            assert "proxy_pass http://127.0.0.1:18080;" in callback
            # Compose escapes dollars in re-usable config output. Verify the input separately.
            interpolated = subprocess.check_output(["docker", "compose", "config", "--environment"], cwd=work, text=True)
            assert "SEAFILE_ADMIN_PASSWORD=" + password in interpolated.splitlines()
            assert services["seafile"]["environment"]["INIT_SEAFILE_ADMIN_PASSWORD"] in (password, password.replace("$", "$$"))
            assert all(services[k]["ports"][0]["host_ip"] == "127.0.0.1" for k in ("seafile", "onlyoffice"))
            oo = services["onlyoffice"]["environment"]
            assert oo["DB_PWD"] == services["onlyoffice-postgres"]["environment"]["POSTGRES_PASSWORD"]
            assert env["RABBITMQ_PASSWORD"] in oo["AMQP_URI"]
            assert oo["JWT_SECRET"] in files["seafile/seahub_settings.fragment.py"]
        print("PASS Compose", name, len(services))
    (root / "logs").mkdir()
    (root / "nginx.conf").write_text("events {}\nhttp { include nginx/*.conf; }\n")
    subprocess.run([os.environ.get("NGINX_BINARY", "nginx"), "-t", "-p", tmp + "/", "-c", "nginx.conf"], check=True)
