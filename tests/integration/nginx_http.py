"""Loopback HTTP test using the real generated site and a competing default vhost."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.nginx.manager import render_dashboard_nginx_conf, _check_http
from backend.core.runner import CommandRunner
from backend.core.bundle import generate

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root / "logs").mkdir()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    files = generate(dict(email="test@example.net", password="ExampleOnly123!", mount="/srv/archive",
                          port=8080, immich_port=2383))["files"]
    for name in ("index.html", "dashboard.js", "dashboard.css", "services.json"):
        (root / name).write_text(files["nginx/" + name])
    site = render_dashboard_nginx_conf(port,root).replace(f"listen {port};",f"listen 127.0.0.1:{port};")
    site = site.replace(f"listen [::]:{port};","")
    conf = f"""daemon off;
events {{}}
http {{
    server {{ listen 127.0.0.1:{port} default_server; server_name _; return 200 original; }}
    {site}
}}
"""
    (root / "nginx.conf").write_text(conf)
    process = subprocess.Popen([os.environ.get("NGINX_BINARY","nginx"),"-p",tmp+"/","-c","nginx.conf"])
    try:
        time.sleep(0.25)
        assert process.poll() is None
        _check_http(CommandRunner(),port,files["nginx/index.html"])
        for host in ("dom.example", "192.168.1.17", "100.72.33.1", "[fd7a:115c:a1e0::3]"):
            content = subprocess.check_output(["curl","--noproxy","*","-fsS","--max-time","3","-H","Host: "+host,
                                               f"http://127.0.0.1:{port}/"], text=True)
            assert content == ("original" if host=="dom.example" else files["nginx/index.html"]), host
        print("PASS HTTP nginx: default site, IPv4, Tailscale, IPv6 Host, published HTML")
    finally:
        process.terminate()
        process.wait(timeout=5)
