#!/usr/bin/env bash
# Odinstalowanie wtyczki Cockpit „Procesy” — domyślnie ZACHOWUJE wszystkie aplikacje, konfigurację i dane!
set -euo pipefail

[[ "$(id -u)" -eq 0 ]] || { echo "Błąd: uruchom odinstalowanie z uprawnieniami root (sudo bash scripts/uninstall.sh)." >&2; exit 1; }

PURGE_CONFIG="false"
if [[ "${1:-}" == "--purge-plugin-config" ]]; then
    PURGE_CONFIG="true"
fi

echo "=== Odinstalowanie wtyczki Cockpit: Procesy (server-manager) ==="

[[ ! -e /var/lib/server-manager/ssh-pending.json ]] || { echo "Najpierw zakończ próbę SSH."; exit 1; }
if [[ "$PURGE_CONFIG" == true && ( -f /etc/systemd/system/server-manager-immich.service || -f /etc/systemd/system/server-manager-seafile.service ) ]]; then
    echo "Zachowaj konfigurację potrzebną do uruchomienia stosów."
    exit 1
fi
if [[ -f /etc/systemd/system/server-manager-power.timer ]]; then
    systemctl disable --now server-manager-power.timer
    python3 /usr/local/lib/server-manager/backend/cli.py power uninstall </dev/null
    rm -f /etc/systemd/system/server-manager-power.{service,timer}
fi
if [[ -f /etc/systemd/system/server-manager-immich.service || -f /etc/systemd/system/server-manager-seafile.service ]]; then
    echo "Pozostawiono pomocnika ochrony dysku używanego przez jednostki aplikacji."
else
    rm -rf /usr/local/lib/server-manager
fi
systemctl disable --now server-manager-links.timer || true
rm -f /etc/systemd/system/server-manager-links.{service,timer}
systemctl daemon-reload
rm -rf /usr/share/cockpit/server-manager

if [[ "${PURGE_CONFIG}" == "true" ]]; then
    echo "Usuwanie lokalnej konfiguracji wtyczki (/etc/server-manager i /var/lib/server-manager)..."
    rm -rf /etc/server-manager /var/lib/server-manager
else
    echo "Zachowano konfigurację lokalną w /etc/server-manager oraz dziennik zadań w /var/lib/server-manager."
fi

echo ""
echo "Wtyczka została odinstalowana."
echo "Wszystkie zainstalowane aplikacje (Immich, Seafile, OnlyOffice, Samba, Tailscale) oraz dane w /srv/archive pozostały NIENARUSZONE."
