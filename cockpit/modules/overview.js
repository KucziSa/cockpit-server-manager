/**
 * Sekcja 1: Przegląd serwera
 */
import { callBackend } from '../components/api.js';
import { clear, el, formatBytes, formatUptime, pill } from '../components/dom.js';
import { t } from '../components/i18n.js';

export async function renderOverview(root, ctx) {
  const data = await callBackend('overview', 'summary');
  clear(root);

  const sys = data.system;
  const guard = data.guard;

  // Critical storage / Mount Guard alert
  if (!guard.ok) {
    root.append(
      el('div', { class: 'alert alert-danger' },
        el('strong', { text: 'Wybierz dysk systemowy lub sprawdź dysk danych ' + data.guard.mount_point }),
        el('span', { text: (guard.errors || []).join(' ') }),
        el('div', { class: 'btn-row' },
          el('button', { type: 'button', class: 'btn btn-primary btn-sm', text: 'Przejdź do Dysków', onClick: () => ctx.navigate('storage') }),
          el('button', { type: 'button', class: 'btn btn-secondary btn-sm', text: 'Otwórz Konfigurator / Odzyskiwanie', onClick: () => ctx.navigate('wizard') }),
        ),
      ),
    );
  }

  // KPI cards
  const temps = sys.temperatures || [];
  const tempText = temps.length ? `${temps[0].temp_c} °C (${temps[0].sensor})` : 'Brak czujnika';
  root.append(
    el('div', { class: 'grid-kpi' },
      el('div', { class: 'card' },
        el('span', { class: 'kpi-label', text: 'Host i czas pracy' }),
        el('div', { class: 'kpi-value', text: sys.hostname }),
        el('span', { class: 'card-meta', text: `${sys.os?.pretty_name || 'Debian'} • uptime: ${formatUptime(sys.uptime_seconds)}` }),
      ),
      el('div', { class: 'card' },
        el('span', { class: 'kpi-label', text: 'Procesor (CPU)' }),
        el('div', { class: 'kpi-value', text: `${sys.cpu.load_percent}%` }),
        el('span', { class: 'card-meta', text: `${sys.cpu.cores} rdzeni • load: ${sys.cpu.load_1m} / ${sys.cpu.load_5m} • ${tempText}` }),
      ),
      el('div', { class: 'card' },
        el('span', { class: 'kpi-label', text: 'Pamięć RAM' }),
        el('div', { class: 'kpi-value', text: `${sys.memory.used_percent}%` }),
        el('span', { class: 'card-meta', text: `${formatBytes(sys.memory.used_bytes)} / ${formatBytes(sys.memory.total_bytes)}` }),
      ),
      el('div', { class: 'card' },
        el('span', { class: 'kpi-label', text: 'Dysk danych (' + data.guard.mount_point + ')' }),
        el('div', { class: 'kpi-value', text: guard.ok ? formatBytes(guard.free_bytes) + ' wolne' : guard.mount?.is_mounted ? 'Sprawdź dysk' : 'Odmontowany' }),
        el('span', { class: 'card-meta', text: guard.ok ? `UUID: ${guard.mount?.uuid || '—'} (${guard.mount?.fstype})` : 'Aplikacje zablokowane dla ochrony danych' }),
      ),
    ),
  );

  // Quick services grid
  const appCards = (data.apps || []).map((app) => {
    const tone = app.install_state === 'running' ? 'ok' : app.install_state === 'stopped' ? '' : 'warn';
    return el('div', { class: 'card' },
      el('div', { class: 'card-head' },
        el('h3', { class: 'card-title', text: app.display_name }),
        pill(t(`appStates.${app.install_state}`, app.install_state), tone),
      ),
      el('p', { class: 'card-meta', text: app.external ? `Wersja ${app.version || '—'} • Docker Compose` : `Wersja: ${app.version || '—'} • Port: ${app.port} • Autostart: ${app.autostart ? 'Włączony' : 'Wyłączony'}` }),
      el('div', { class: 'btn-row' },
        el('button', { type: 'button', class: 'btn btn-secondary btn-sm', text: 'Zarządzaj', onClick: () => ctx.navigate(app.app) }),
      ),
    );
  });

  const infraCard = el('div', { class: 'card' },
    el('div', { class: 'card-head' },
      el('h3', { class: 'card-title', text: 'Usługi infrastruktury' }),
    ),
    el('div', { class: 'btn-row' },
      pill(`Docker: ${data.docker.running ? 'Działa' : 'Zatrzymany'}`, data.docker.running ? 'ok' : 'warn'),
      pill(`Samba: ${data.samba.running ? 'Działa' : 'Zatrzymana'}`, data.samba.running ? 'ok' : ''),
      pill(`Tailscale: ${data.tailscale.connected ? 'Połączony' : data.tailscale.backend_state}`, data.tailscale.connected ? 'ok' : 'warn'),
    ),
    el('p', { class: 'card-meta', text: `Tailscale IPv4: ${data.tailscale.ipv4 || '—'} • MagicDNS: ${data.tailscale.magic_dns || '—'}` }),
    el('div', { class: 'btn-row' },
      el('button', { type: 'button', class: 'btn btn-primary btn-sm', text: 'Konfigurator serwera', onClick: () => ctx.navigate('wizard') }),
      el('button', { type: 'button', class: 'btn btn-secondary btn-sm', text: 'Diagnostyka (Doctor)', onClick: () => ctx.navigate('diagnostics') }),
    ),
  );

  root.append(el('div', { class: 'grid-2' }, ...appCards, infraCard));
}
