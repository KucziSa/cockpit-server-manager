/**
 * Sekcja 10: Aktualizacje aplikacji i strumieniowe kopie zapasowe (>100 GB)
 */
import { callBackend } from '../components/api.js';
import { clear, el, formatBytes, pill } from '../components/dom.js';
import { confirmDialog } from '../components/modal.js';
import { composeUpdateButton } from './apps.js';
import { showToast } from '../components/toast.js';

export async function renderUpdates(root, ctx) {
  const [upd, backupsData] = await Promise.all([
    callBackend('backup', 'updates-check'),
    callBackend('backup', 'list'),
  ]);
  clear(root);

  const managed = (app) => app.installed && (!app.external || (app.existing?.supported && app.storage_ok));
  const existing = ['immich','seafile'].filter(id=>upd[id].external && managed(upd[id]));
  const targets = [
    managed(upd.immich) && 'Immich',
    managed(upd.seafile) && 'Seafile z OnlyOffice',
    upd.tailscale.installed && 'Tailscale',
  ].filter(Boolean);
  function stackRow(id, name) {
    const app = upd[id];
    const label = app.external ? (managed(app) ? 'Docker Compose' : 'Sprawdź projekt') : !app.installed ? 'Niezainstalowana'
      : app.source === 'unverified' ? 'Nie udało się sprawdzić' : app.update_available ? 'Dostępna aktualizacja' : 'Wersja zgodna';
    const current = id === 'seafile' ? `${app.current || '—'} / OO ${app.onlyoffice_current || '—'}` : app.current;
    const available = id === 'seafile' ? `${app.available} / OO ${app.onlyoffice_available}` : app.available;
    return el('tr', {},
      el('td', { text: name }),
      el('td', { class: 'mono', text: current || '—' }),
      el('td', { class: 'mono', text: app.external ? app.existing?.channel || '—' : available || '—' }),
      el('td', {}, pill(label, app.external || !app.installed ? '' : app.update_available ? 'warn' : 'ok')),
      el('td', {}, app.external
        ? composeUpdateButton(id, app, ctx)
        : el('button', {type:'button', class:'btn btn-primary btn-sm', disabled:!managed(app),
          text: id === 'immich' ? 'Aktualizuj Immich' : 'Aktualizuj Seafile',
          onClick:()=>ctx.runJob(id, 'update', {}, 'Aktualizacja ' + name)})),
    );
  }
  const rows = [
    stackRow('immich', 'Immich'),
    stackRow('seafile', 'Seafile + OnlyOffice'),
    el('tr', {},
      el('td', { text: 'Tailscale' }),
      el('td', { class: 'mono', text: upd.tailscale.current || '—' }),
      el('td', { text: 'Repozytorium APT' }),
      el('td', {}, pill(upd.tailscale.installed ? 'Zainstalowany' : 'Niezainstalowany', upd.tailscale.installed ? 'ok' : '')),
      el('td', {},
        el('button', {
          type: 'button',
          class: 'btn btn-secondary btn-sm',
          disabled: !upd.tailscale.installed,
          text: 'Aktualizuj Tailscale',
          onClick: () => ctx.runJob('tailscale', 'update', {}, 'Aktualizacja Tailscale'),
        }),
      ),
    ),
  ];

  root.append(
    el('div', { class: 'card' },
      el('div', { class: 'card-head' },
        el('h3', { class: 'card-title', text: 'Aktualizacje aplikacji' }),
        el('button', {
          type: 'button',
          class: 'btn btn-primary btn-sm',
          disabled: !targets.length,
          text: 'Aktualizuj wszystkie aplikacje',
          onClick: async () => {
            const ok = await confirmDialog({
              title: 'Aktualizacja wszystkich aplikacji',
              message: `Masz aktualną kopię danych? Aktualizacja obejmie ${targets.join(', ')}. Możliwa jest przerwa w dostępie.`,
              confirmText: 'Aktualizuj wszystko',
            });
            if (!ok) return;
            await ctx.runJob('backup', 'update-all', {existing, confirmed:true}, 'Aktualizacja wszystkich aplikacji');
          },
        }),
      ),
      el('p',{class:'card-meta',text:'Dla istniejących projektów pobieramy obrazy według tagów Compose. Przejście na v4 i PostgreSQL 19 znajdziesz osobno w zakładce Immich. Przed aktualizacją wykonaj kopię danych i baz.'}),
      el('div', { class: 'table-wrap' },
        el('table', {},
          el('thead', {}, el('tr', {},
            el('th', { text: 'Aplikacja' }),
            el('th', { text: 'Zainstalowana' }),
            el('th', { text: 'Wersja lub kanał' }),
            el('th', { text: 'Status' }),
            el('th', { text: 'Akcja' }),
          )),
          el('tbody', {}, ...rows),
        ),
      ),
    ),
  );

  // Streaming backup card
  const targetDirInput = el('input', { type: 'text', value: '/var/backups/server-manager', placeholder: '/mnt/backup-usb' });
  const scopeSelect = el('select', {},
    el('option', { value: 'config_and_db', text: 'Konfiguracja + spójne zrzuty baz danych (zalecane przed aktualizacją)' }),
    el('option', { value: 'config', text: 'Tylko konfiguracja wtyczki' }),
    el('option', { value: 'full', text: 'Pliki użytkowników + SQL + konfiguracja (dane poufne)' }),
  );

  const bRows = (backupsData.backups || []).map((b) =>
    el('tr', {},
      el('td', { text: b.created_at }),
      el('td', {}, pill(b.scope)),
      el('td', { class: 'mono', text: b.bundle_dir }),
      el('td', { text: (b.artifacts || []).map((a) => `${a.name} (${formatBytes(a.size)})`).join(', ') }),
    ),
  );

  root.append(
    el('div', { class: 'card' },
      el('h3', { class: 'card-title', text: 'Kopie zapasowe i eksport konfiguracji' }),
      el('p', { class: 'card-meta', text: 'Na kopię wybierz katalog na innym dysku. Przy danych na dysku systemowym domyślny katalog /var/backups może znajdować się na tym samym nośniku. Podczas tworzenia kopii bazy muszą działać. Przechowuj też oddzielnie prywatną kopię plików .env.' }),
      el('div', { class: 'form-grid' },
        el('div', { class: 'field' }, el('label', { text: 'Katalog docelowy kopii na serwerze' }), targetDirInput),
        el('div', { class: 'field' }, el('label', { text: 'Zakres kopii' }), scopeSelect),
      ),
      el('div', { class: 'btn-row' },
        el('button', {
          type: 'button',
          class: 'btn btn-primary btn-sm',
          text: 'Uruchom kopię zapasową',
          onClick: () => ctx.runJob('backup', 'run', { target_dir: targetDirInput.value.trim(), scope: scopeSelect.value }, 'Tworzenie kopii zapasowej'),
        }),
        el('button', {
          type: 'button',
          class: 'btn btn-secondary btn-sm',
          text: 'Eksportuj konfigurację JSON',
          onClick: async () => {
            const exported = await callBackend('backup', 'export-config');
            const blob = new Blob([JSON.stringify(exported, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const a = el('a', { href: url, download: 'server-manager-config.json' });
            a.click();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
            showToast('Pobrano plik eksportu konfiguracji (bez jawnych haseł baz).', 'ok');
          },
        }),
      ),
      el('div', { class: 'table-wrap' },
        el('table', {},
          el('thead', {}, el('tr', {},
            el('th', { text: 'Data' }),
            el('th', { text: 'Zakres' }),
            el('th', { text: 'Lokalizacja' }),
            el('th', { text: 'Pliki z sumami SHA-256' }),
          )),
          el('tbody', {}, ...(bRows.length ? bRows : [el('tr', {}, el('td', { colspan: 4, text: 'Brak zapisanych kopii w domyślnym katalogu.' }))])),
        ),
      ),
    ),
  );
}
