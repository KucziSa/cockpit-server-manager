#!/usr/bin/env bash
# Instalator wtyczki Cockpit „Procesy” (server-manager) dla Debiana 13+ (x86_64)
set -euo pipefail

[[ "$(id -u)" -eq 0 ]] || { echo "Błąd: uruchom instalator z uprawnieniami root (sudo bash scripts/install.sh)." >&2; exit 1; }

[[ ! -e /var/lib/server-manager/ssh-pending.json ]] || { echo "Najpierw zakończ próbę SSH."; exit 1; }
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_SRC="$(cd -- "${SCRIPT_DIR}/.." && pwd)"

COCKPIT_DST="/usr/share/cockpit/server-manager"
LIB_DST="/usr/local/lib/server-manager"
CONFIG_DIR="/etc/server-manager"
STATE_DIR="/var/lib/server-manager"
BACKUP_DIR="/var/backups/server-manager"

echo "=== Instalacja wtyczki Cockpit: Procesy (server-manager) ==="

# 1. Sprawdzenie systemu i architektury
if [[ -f /etc/os-release ]]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    echo "System: ${PRETTY_NAME:-Linux} ($(uname -m))"
    if [[ "${ID:-}" != "debian" && "${ID_LIKE:-}" != *"debian"* ]]; then
        echo "Ostrzeżenie: docelowy system to Debian 13+ (wykryto: ${ID:-unknown}). Kontynuuję ostrożnie..."
    fi
fi

# 2. Instalacja wymaganych podstawowych zależności (nie instaluje Immich/Seafile/Samby/Tailscale!)
MISSING_PKGS=()
command -v python3 >/dev/null 2>&1 || MISSING_PKGS+=(python3)
[[ -d /usr/share/cockpit/base1 ]] || MISSING_PKGS+=(cockpit)
command -v curl >/dev/null 2>&1 || MISSING_PKGS+=(curl ca-certificates)
command -v ethtool >/dev/null 2>&1 || MISSING_PKGS+=(ethtool)
command -v smartctl >/dev/null 2>&1 || MISSING_PKGS+=(smartmontools)
command -v ss >/dev/null 2>&1 || MISSING_PKGS+=(iproute2)
# nginx is optional. The dashboard checks port 80 before requesting it through APT.

if (( ${#MISSING_PKGS[@]} > 0 )); then
    echo "Instalacja brakujących pakietów bazowych: ${MISSING_PKGS[*]}"
    DEBIAN_FRONTEND=noninteractive apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-remove "${MISSING_PKGS[@]}"
fi

# 3. Kopia zapasowa poprzedniej wersji (jeśli istnieje)
STAMP="$(date +%Y%m%d-%H%M%S)"
install -d -m 700 "${BACKUP_DIR}"
if [[ -d "${COCKPIT_DST}" || -d "${LIB_DST}" ]]; then
    PREV_BAK="${BACKUP_DIR}/plugin-${STAMP}"
    install -d -m 700 "${PREV_BAK}"
    [[ -d "${COCKPIT_DST}" ]] && cp -a "${COCKPIT_DST}" "${PREV_BAK}/cockpit"
    [[ -d "${LIB_DST}" ]] && cp -a "${LIB_DST}" "${PREV_BAK}/lib"
    echo "Utworzono kopię poprzedniej instalacji w: ${PREV_BAK}"
fi

# 4. Instalacja plików frontendu Cockpit
rm -rf "${COCKPIT_DST}"
install -d -m 755 "${COCKPIT_DST}"
cp -a "${PLUGIN_SRC}/cockpit/." "${COCKPIT_DST}/"
python3 "${PLUGIN_SRC}/scripts/package.py" "${COCKPIT_DST}/server-manager.tar.gz"
if [[ -f /usr/share/cockpit/procesy/manifest.json ]]; then
    sed -i 's/"label": "Procesy"/"label": "Procesy · Server Manager"/' "${COCKPIT_DST}/manifest.json"
fi
find "${COCKPIT_DST}" -type d -exec chmod 755 {} +
find "${COCKPIT_DST}" -type f -exec chmod 644 {} +

# 5. Instalacja backendu, stosów i szablonów (tylko odczyt dla zwykłych użytkowników)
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

# 6. Katalogi konfiguracyjne i stanu (zachowuje istniejące pliki!)
install -d -m 700 "${CONFIG_DIR}" "${CONFIG_DIR}/stacks" "${STATE_DIR}" "${STATE_DIR}/jobs" "${STATE_DIR}/locks"

# 7. Upewnienie się, że cockpit.socket jest włączony
systemctl enable --now cockpit.socket

# 8. Weryfikacja instalacji
python3 "${LIB_DST}/backend/cli.py" system overview </dev/null >/dev/null

HOST_NAME="$(hostname -f 2>/dev/null || hostname)"
HOST_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"

echo ""
echo "=== Instalacja zakończona pomyślnie ==="
echo "Aplikacje (Immich, Seafile, Samba, Tailscale) NIE zostały zainstalowane automatycznie."
echo "Otwórz Cockpit w przeglądarce i przejdź do zakładki „Procesy”:"
echo "  - https://${HOST_NAME}:9090/server-manager"
[[ -n "${HOST_IP}" ]] && echo "  - https://${HOST_IP}:9090/server-manager"
echo ""
echo "Diagnostyka: sudo bash ${PLUGIN_SRC}/scripts/doctor.sh"
