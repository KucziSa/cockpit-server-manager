#!/usr/bin/env bash
# Diagnostyka wtyczki Cockpit „Procesy” (server-manager)
set -euo pipefail

CLI="/usr/local/lib/server-manager/backend/cli.py"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
FALLBACK_CLI="$(cd -- "${SCRIPT_DIR}/.." && pwd)/backend/cli.py"

echo "=== Diagnostyka Server Manager (Procesy) ==="

if [[ -f /usr/share/cockpit/server-manager/manifest.json ]]; then
    echo "[OK] Manifest Cockpita obecny: /usr/share/cockpit/server-manager/manifest.json"
else
    echo "[WARN] Wtyczka nie jest jeszcze zainstalowana w /usr/share/cockpit/server-manager/"
fi

TARGET_CLI="${CLI}"
if [[ ! -f "${TARGET_CLI}" ]]; then
    TARGET_CLI="${FALLBACK_CLI}"
    echo "[INFO] Używam lokalnego backendu z repozytorium: ${TARGET_CLI}"
fi

python3 - "${TARGET_CLI}" <<'PY'
import json, subprocess, sys
cli = sys.argv[1]
proc = subprocess.run(["python3", cli, "diagnostics", "doctor"], text=True, capture_output=True)
try:
    payload = json.loads(proc.stdout)
except Exception:
    print("[ERROR] Nieprawidłowa odpowiedź JSON:", proc.stdout, proc.stderr)
    sys.exit(1)

if not payload.get("ok"):
    print("[ERROR]", payload.get("error"))
    sys.exit(1)

data = payload["data"]
for c in data["checks"]:
    tag = "OK" if c["ok"] else c["status"].upper()
    print(f"[{tag}] ({c['category']}) {c['name']}: {c['detail']}")

s = data["summary"]
print(f"\nPodsumowanie: {s['passed']}/{s['total']} OK | ostrzeżeń: {s['warnings']} | błędów: {s['errors']}")
sys.exit(0 if data["ok"] else 2)
PY
