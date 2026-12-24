/**
 * Sekcja 6: Samba i użytkownicy (natywna usługa smbd, realne role bez sudo, udziały + testparm)
 */
import { callBackend } from '../components/api.js';
import { clear, copyText, el, pill } from '../components/dom.js';
import { t } from '../components/i18n.js';
import { confirmDialog, showLogDialog } from '../components/modal.js';
import { showToast } from '../components/toast.js';

export async function renderSamba(root, ctx) {
  const data = await callBackend('samba', 'status');
  clear(root);

  const svc = data.service;
  const autoCheck = el('input', { type: 'checkbox', checked: Boolean(svc.autostart), disabled: !svc.installed });
  autoCheck.addEventListener('change', async () => {
    await callBackend('samba', autoCheck.checked ? 'autostart-on' : 'autostart-off');
    showToast(`Autostart Samba: ${autoCheck.checked ? 'Włączony' : 'Wyłączony'}.`, 'ok');
    ctx.refresh();
  });

  root.append(
    el('div', { class: 'card' },
      el('div', { class: 'card-head' },
        el('div', {},
          el('h3', { class: 'card-title', text: 'Usługa Samba (smbd.service)' }),
          el('p', { class: 'card-meta', text: `Domyślna wykryta lokalizacja XDG: ${data.default_location?.suggested_path || '—'}` }),
        ),
        pill(svc.running ? 'Działa' : svc.installed ? 'Zatrzymana' : 'Niezainstalowana', svc.running ? 'ok' : 'warn'),
      ),
      el('label', { class: 'toggle-row' }, autoCheck, el('span', { text: 'Autostart usługi Samba (niezależny od stanu)' })),
      el('div', { class: 'btn-row' },
        !svc.installed
          ? el('button', { type: 'button', class: 'btn btn-primary', text: 'Zainstaluj Sambę', onClick: () => ctx.runJob('samba', 'install', {}, 'Instalacja Samba') })
          : [
              el('button', { type: 'button', class: 'btn btn-primary btn-sm', disabled: svc.running, text: 'Uruchom', onClick: async () => { await callBackend('samba', 'start'); ctx.refresh(); } }),
              el('button', { type: 'button', class: 'btn btn-secondary btn-sm', disabled: !svc.running, text: 'Zatrzymaj', onClick: async () => { await callBackend('samba', 'stop'); ctx.refresh(); } }),
              el('button', { type: 'button', class: 'btn btn-secondary btn-sm', text: 'Restart', onClick: async () => { await callBackend('samba', 'restart'); ctx.refresh(); } }),
              el('button', {
                type: 'button',
                class: 'btn btn-ghost btn-sm',
                text: 'Logi',
                onClick: async () => {
                  const res = await callBackend('samba', 'logs');
                  showLogDialog('Logi Samba (smbd)', res.logs);
                },
              }),
            ],
      ),
    ),
  );

  // Users table + Add User form
  const userRows = (data.users || []).map((u) =>
    el('tr', {},
      el('td', { class: 'mono', text: u.username }),
      el('td', {}, pill(u.status, u.enabled ? 'ok' : 'danger')),
      el('td', { text: t(`roles.${u.role}`, u.role) }),
      el('td', { class: 'mono', text: (u.groups || []).join(', ') || '—' }),
      el('td', { text: (u.shares || []).map((s) => `${s.share} (${s.access.toUpperCase()})`).join(', ') || '—' }),
      el('td', {},
        el('div', { class: 'btn-row' },
          el('button', {
            type: 'button',
            class: 'btn btn-secondary btn-sm',
            text: u.enabled ? 'Zablokuj' : 'Odblokuj',
            onClick: async () => {
              await callBackend('samba', 'user', { operation: u.enabled ? 'lock' : 'unlock', username: u.username });
              showToast(`${u.enabled ? 'Zablokowano' : 'Odblokowano'} konto ${u.username}.`, 'ok');
              ctx.refresh();
            },
          }),
          el('button', {
            type: 'button',
            class: 'btn btn-danger btn-sm',
            text: 'Usuń z Samby',
            onClick: async () => {
              const ok = await confirmDialog({
                title: `Usunięcie dostępu Samba: ${u.username}`,
                message: `Usunąć użytkownika ${u.username} z Samby? Konto systemowe Linux oraz katalog domowy zostaną zachowane.`,
                confirmText: 'Usuń dostęp Samba',
                danger: true,
              });
              if (!ok) return;
              await callBackend('samba', 'user', { operation: 'remove', username: u.username });
              showToast(`Usunięto konto Samba ${u.username}.`, 'ok');
              ctx.refresh();
            },
          }),
        ),
      ),
    ),
  );

  const uName = el('input', { type: 'text', placeholder: 'np. jan' });
  const uPass = el('input', { type: 'password', placeholder: 'min. 6 znaków' });
  const uRole = el('select', {},
    el('option', { value: 'rw', text: 'Użytkownik RW (odczyt i zapis)' }),
    el('option', { value: 'ro', text: 'Użytkownik RO (tylko odczyt)' }),
    el('option', { value: 'share_admin', text: 'Administrator udziałów (bez sudo)' }),
    el('option', { value: 'custom', text: 'Dostęp niestandardowy' }),
  );

  root.append(
    el('div', { class: 'card' },
      el('h3', { class: 'card-title', text: 'Użytkownicy Samba' }),
      el('div', { class: 'table-wrap' },
        el('table', {},
          el('thead', {}, el('tr', {},
            el('th', { text: 'Użytkownik' }),
            el('th', { text: 'Status' }),
            el('th', { text: 'Rola' }),
            el('th', { text: 'Grupy' }),
            el('th', { text: 'Udziały / Uprawnienia' }),
            el('th', { text: 'Akcje' }),
          )),
          el('tbody', {}, ...(userRows.length ? userRows : [el('tr', {}, el('td', { colspan: 6, text: 'Brak użytkowników Samba.' }))])),
        ),
      ),
      el('div', { class: 'form-grid' },
        el('div', { class: 'field' }, el('label', { text: 'Nazwa użytkownika' }), uName),
        el('div', { class: 'field' }, el('label', { text: 'Hasło Samba' }), uPass),
        el('div', { class: 'field' }, el('label', { text: 'Rola (odwzorowana w grupach)' }), uRole),
      ),
      el('div', { class: 'btn-row' },
        el('button', {
          type: 'button',
          class: 'btn btn-primary btn-sm',
          text: 'Dodaj użytkownika',
          onClick: async () => {
            try {
              await callBackend('samba', 'user', { operation: 'add', username: uName.value.trim(), password: uPass.value, role: uRole.value });
              uName.value = '';
              uPass.value = '';
              showToast('Dodano użytkownika Samba.', 'ok');
              ctx.refresh();
            } catch (err) {
              showToast(err.message, 'error');
            }
          },
        }),
        el('button', {
          type: 'button',
          class: 'btn btn-secondary btn-sm',
          text: 'Zmień hasło istniejącego',
          onClick: async () => {
            try {
              await callBackend('samba', 'user', { operation: 'password', username: uName.value.trim(), password: uPass.value });
              uPass.value = '';
              showToast('Zmieniono hasło użytkownika Samba.', 'ok');
            } catch (err) {
              showToast(err.message, 'error');
            }
          },
        }),
      ),
    ),
  );

  // Shares table + Add Share form
  const shareRows = (data.shares || []).map((s) =>
    el('tr', {},
      el('td', { class: 'mono', text: s.name }),
      el('td', { class: 'mono', text: s.path }),
      el('td', {}, pill(s.managed ? 'Zarządzany' : 'Zewnętrzny (chroniony)', s.managed ? 'ok' : 'warn')),
      el('td', { text: `${s.read_only ? 'RO' : 'RW'} • ${s.browseable ? 'Widoczny' : 'Ukryty'}` }),
      el('td', {},
        el('button', {
          type: 'button',
          class: 'btn btn-ghost btn-sm mono',
          text: `Kopiuj ${s.smb_url}`,
          onClick: async () => {
            await copyText(s.smb_url);
            showToast(`Skopiowano ${s.smb_url}`, 'ok');
          },
        }),
      ),
      el('td', {},
        s.managed
          ? el('button', {
              type: 'button',
              class: 'btn btn-danger btn-sm',
              text: 'Usuń udział',
              onClick: async () => {
                await callBackend('samba', 'share-delete', { name: s.name });
                showToast(`Usunięto udział ${s.name} (pliki zachowane).`, 'ok');
                ctx.refresh();
              },
            })
          : pill('Niezarządzany', ''),
      ),
    ),
  );

  const sName = el('input', { type: 'text', value: 'samba', placeholder: 'samba' });
  const sPath = el('input', { type: 'text', value: data.default_location?.suggested_path || '/srv/samba/share' });
  const sRo = el('input', { type: 'checkbox' });
  const sBrowse = el('input', { type: 'checkbox', checked: true });

  root.append(
    el('div', { class: 'card' },
      el('h3', { class: 'card-title', text: 'Udziały sieciowe SMB (walidacja testparm)' }),
      el('div', { class: 'table-wrap' },
        el('table', {},
          el('thead', {}, el('tr', {},
            el('th', { text: 'Nazwa' }),
            el('th', { text: 'Katalog' }),
            el('th', { text: 'Typ' }),
            el('th', { text: 'Tryb' }),
            el('th', { text: 'Adres SMB' }),
            el('th', { text: 'Akcje' }),
          )),
          el('tbody', {}, ...(shareRows.length ? shareRows : [el('tr', {}, el('td', { colspan: 6, text: 'Brak udziałów.' }))])),
        ),
      ),
      el('div', { class: 'form-grid' },
        el('div', { class: 'field' }, el('label', { text: 'Nazwa udziału' }), sName),
        el('div', { class: 'field' }, el('label', { text: 'Ścieżka katalogu (bez .server-manager)' }), sPath),
      ),
      el('div', { class: 'btn-row' },
        el('label', { class: 'toggle-row' }, sBrowse, el('span', { text: 'Widoczny w sieci' })),
        el('label', { class: 'toggle-row' }, sRo, el('span', { text: 'Tylko do odczytu' })),
        el('button', {
          type: 'button',
          class: 'btn btn-primary btn-sm',
          text: 'Zapisz udział',
          onClick: async () => {
            try {
              await callBackend('samba', 'share-save', {
                name: sName.value.trim(),
                path: sPath.value.trim(),
                browseable: sBrowse.checked,
                read_only: sRo.checked,
                enabled: true,
              });
              showToast('Zapisano udział Samba i zweryfikowano przez testparm.', 'ok');
              ctx.refresh();
            } catch (err) {
              showToast(err.message, 'error');
            }
          },
        }),
      ),
    ),
  );
}
