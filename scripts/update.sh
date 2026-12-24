#!/usr/bin/env bash
# Bezpieczna aktualizacja samej wtyczki Cockpit (NIE aktualizuje aplikacji ani konfiguracji)
set -euo pipefail

[[ "$(id -u)" -eq 0 ]] || { echo "Błąd: uruchom aktualizację z uprawnieniami root (sudo bash scripts/update.sh)." >&2; exit 1; }

[[ ! -e /var/lib/server-manager/ssh-pending.json ]] || { echo "Najpierw zakończ próbę SSH."; exit 1; }
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_SRC="$(cd -- "${SCRIPT_DIR}/.." && pwd)"

COCKPIT_DST="/usr/share/cockpit/server-manager"
LIB_DST="/usr/local/lib/server-manager"
BACKUP_DIR="/var/backups/server-manager"

echo "=== Aktualizacja wtyczki Cockpit: Procesy (server-manager) ==="

STAMP="$(date +%Y%m%d-%H%M%S)"
BAK="${BACKUP_DIR}/update-${STAMP}"
install -d -m 700 "${BAK}"
[[ -d "${COCKPIT_DST}" ]] && cp -a "${COCKPIT_DST}" "${BAK}/cockpit"
[[ -d "${LIB_DST}" ]] && cp -a "${LIB_DST}" "${BAK}/lib"
echo "Kopia poprzedniej wersji zapisana w: ${BAK}"

rm -rf "${COCKPIT_DST}"
install -d -m 755 "${COCKPIT_DST}"
cp -a "${PLUGIN_SRC}/cockpit/." "${COCKPIT_DST}/"
python3 "${PLUGIN_SRC}/scripts/package.py" "${COCKPIT_DST}/server-manager.tar.gz"
if [[ -f /usr/share/cockpit/procesy/manifest.json ]]; then
    sed -i 's/"label": "Procesy"/"label": "Procesy · Server Manager"/' "${COCKPIT_DST}/manifest.json"
fi
find "${COCKPIT_DST}" -type d -exec chmod 755 {} +
find "${COCKPIT_DST}" -type f -exec chmod 644 {} +

rm -rf "${LIB_DST}"
install -d -m 755 "${LIB_DST}/backend" "${LIB_DST}/stacks" "${LIB_DST}/templates"
cp -a "${PLUGIN_SRC}/backend/." "${LIB_DST}/backend/"
cp -a "${PLUGIN_SRC}/stacks/." "${LIB_DST}/stacks/"
cp -a "${PLUGIN_SRC}/templates/." "${LIB_DST}/templates/"
chown -R root:root "${COCKPIT_DST}" "${LIB_DST}"
chmod -R go-w "${LIB_DST}"
chmod 755 "${LIB_DST}/backend/cli.py"
install -m 644 "${PLUGIN_SRC}/ARCHITECTURE.md" "${LIB_DST}/"
install -m 644 "${LIB_DST}"/templates/systemd/server-manager-links.{service,timer} /etc/systemd/system/
install -m 644 "${LIB_DST}"/templates/systemd/server-manager-power.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now server-manager-links.timer

python3 "${LIB_DST}/backend/cli.py" system overview </dev/null >/dev/null

echo "Zaktualizowano wtyczkę Procesy."
echo "Istniejące konfiguracje (/etc/server-manager), autostart, aplikacje i dane (/srv/archive) zostały zachowane."
