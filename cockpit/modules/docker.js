/**
 * Sekcja 5: Kontenery Docker (instalacja silnika, grupowanie per aplikacja, metryki, logi)
 */
import { callBackend } from '../components/api.js';
import { clear, el, pill } from '../components/dom.js';
import { showLogDialog } from '../components/modal.js';
import { showToast } from '../components/toast.js';

export async function renderDocker(root, ctx) {
  const data = await callBackend('docker', 'containers');
  clear(root);

  const dk = data.docker;
  root.append(
    el('div', { class: 'card' },
      el('div', { class: 'card-head' },
        el('div', {},
          el('h3', { class: 'card-title', text: 'Silnik Docker i Docker Compose v2' }),
          el('p', { class: 'card-meta', text: dk.installed ? `${dk.version} • ${dk.compose_version || 'brak Compose v2'}` : 'Docker nie jest zainstalowany.' }),
        ),
        pill(dk.running ? 'Działa' : dk.daemon_state, dk.running ? 'ok' : 'warn'),
      ),
      !dk.installed || !dk.compose_v2
        ? el('div', { class: 'btn-row' },
            el('button', {
              type: 'button',
              class: 'btn btn-primary',
              text: 'Zainstaluj Docker Engine i Compose (Docker Stable)',
              onClick: () => ctx.runJob('docker', 'install', {}, 'Instalacja Docker CE + Compose v2'),
            }),
          )
        : null,
    ),
  );

  const groupTitles = {
    immich: 'Immich',
    seafile: 'Seafile + OnlyOffice',
    external: 'Pozostałe / zewnętrzne kontenery (chronione przed usuwaniem)',
  };

  for (const [groupKey, title] of Object.entries(groupTitles)) {
    const items = data.groups?.[groupKey] || [];
    if (!items.length && groupKey === 'external') continue;

    const rows = items.map((c) =>
      el('tr', {},
        el('td', {},
          el('strong', { text: c.name }),
          el('div', { class: 'card-meta mono', text: `${c.image}${c.image_size ? ` (${c.image_size})` : ''}` }),
        ),
        el('td', {},
          pill(c.status, c.running ? 'ok' : ''),
          c.health && c.health !== 'none' ? el('div', { class:'health-line' }, pill(c.health, c.health === 'healthy' ? 'ok' : 'warn')) : null,
        ),
        el('td', { class: 'mono', text: `${c.cpu_percent || '—'} / ${c.mem_usage || '—'}` }),
        el('td', { class: 'mono', text: (c.ports || []).join(', ') || '—' }),
        el('td', {}, pill(c.managed ? 'Zarządzany' : 'Zewnętrzny', c.managed ? 'ok' : 'warn')),
        el('td', {},
          el('div', { class: 'btn-row' },
            el('button', {
              type: 'button',
              class: 'btn btn-secondary btn-sm',
              text: c.running ? 'Stop' : 'Start',
              onClick: async () => {
                await callBackend('docker', c.running ? 'stop' : 'start', { name: c.name });
                showToast(`Kontener ${c.name}: ${c.running ? 'zatrzymany' : 'uruchomiony'}.`, 'ok');
                ctx.refresh();
              },
            }),
            el('button', {
              type: 'button',
              class: 'btn btn-ghost btn-sm',
              text: 'Restart',
              onClick: async () => {
                await callBackend('docker', 'restart', { name: c.name });
                showToast(`Zrestartowano kontener ${c.name}.`, 'ok');
                ctx.refresh();
              },
            }),
            el('button', {
              type: 'button',
              class: 'btn btn-ghost btn-sm',
              text: 'Logi',
              onClick: async () => {
                const res = await callBackend('docker', 'logs', { name: c.name, tail: 250 });
                showLogDialog(`Logi kontenera ${c.name}`, res.logs);
              },
            }),
            el('button', {
              type: 'button',
              class: 'btn btn-ghost btn-sm',
              text: 'Szczegóły',
              onClick: async () => {
                const det = await callBackend('docker', 'details', { name: c.name });
                showLogDialog(`Szczegóły kontenera ${c.name} (sekrety zamaskowane)`, JSON.stringify(det, null, 2));
              },
            }),
          ),
        ),
      ),
    );

    root.append(
      el('div', { class: 'card' },
        el('h3', { class: 'card-title', text: title }),
        el('div', { class: 'table-wrap' },
          el('table', {},
            el('thead', {}, el('tr', {},
              el('th', { text: 'Kontener / Obraz' }),
              el('th', { text: 'Stan / Zdrowie' }),
              el('th', { text: 'CPU / RAM' }),
              el('th', { text: 'Porty' }),
              el('th', { text: 'Zarządzanie' }),
              el('th', { text: 'Akcje' }),
            )),
            el('tbody', {}, ...(rows.length ? rows : [el('tr', {}, el('td', { colspan: 6, text: 'Brak kontenerów w tej grupie.' }))])),
          ),
        ),
      ),
    );
  }
}
