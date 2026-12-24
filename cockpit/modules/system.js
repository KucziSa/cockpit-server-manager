/**
 * Sekcja 9: Ustawienia systemowe (tryb GUI/CLI, przycisk zasilania, metryki, restart/wyłączenie)
 */
import { callBackend } from '../components/api.js';
import { clear, el, formatBytes, formatUptime, pill } from '../components/dom.js';
import { confirmDialog } from '../components/modal.js';
import { showToast } from '../components/toast.js';

export async function renderSystem(root, ctx) {
  const sys = await callBackend('system', 'overview');
  clear(root);

  const boot = sys.boot_mode;
  const power = sys.power_button;

  // Boot mode card
  const bootSelect = el('select', {},
    el('option', { value: 'multi-user', text: 'Bez GUI — tryb serwerowy (multi-user.target)', selected: !boot.default_gui }),
    el('option', { value: 'graphical', text: 'Z GUI — pulpit graficzny (graphical.target)', selected: boot.default_gui }),
  );

  root.append(
    el('div', { class: 'grid-2' },
      el('div', { class: 'card' },
        el('div', { class: 'card-head' },
          el('h3', { class: 'card-title', text: 'Tryb uruchamiania systemu (systemd)' }),
          pill(boot.current_gui_active ? 'GUI aktywne teraz' : 'Tryb tekstowy teraz', boot.current_gui_active ? 'warn' : 'ok'),
        ),
        el('p', { class: 'card-meta', text: `Domyślny cel startu: ${boot.default_target} • Środowisko graficzne: ${boot.gui_installed ? `zainstalowane (${boot.display_manager})` : 'brak GUI'}` }),
        !boot.gui_installed ? el('div', { class: 'alert alert-warn' }, 'Środowisko graficzne nie jest zainstalowane. Serwer działa wyłącznie w trybie bez GUI.') : null,
        el('div', { class: 'field' }, el('label', { text: 'Trwały domyślny tryb uruchamiania' }), bootSelect),
        el('div', { class: 'btn-row' },
          el('button', {
            type: 'button',
            class: 'btn btn-primary btn-sm',
            text: 'Zapisz domyślny tryb',
            onClick: async () => {
              try {
                await callBackend('system', 'boot-set', { mode: bootSelect.value, scope: 'default' });
                showToast('Zapisano domyślny tryb uruchamiania (usługi serwerowe pozostają aktywne).', 'ok');
                ctx.refresh();
              } catch (err) {
                showToast(err.message, 'error');
              }
            },
          }),
          boot.gui_installed
            ? el('button', {
                type: 'button',
                class: 'btn btn-secondary btn-sm',
                text: boot.current_gui_active ? 'Wyłącz GUI jednorazowo' : 'Uruchom GUI jednorazowo',
                onClick: async () => {
                  await callBackend('system', 'boot-set', { mode: boot.current_gui_active ? 'multi-user' : 'graphical', scope: 'once' });
                  showToast('Zmieniono bieżący stan sesji GUI.', 'ok');
                  ctx.refresh();
                },
              })
            : null,
        ),
      ),

      // Power button card
      (() => {
        const pSel = el('select', {},
          el('option', { value: 'poweroff', text: 'Zamknij system (poweroff — zalecane)', selected: power.action === 'poweroff' || power.action === 'default' }),
          el('option', { value: 'suspend', text: 'Uśpij (suspend)', selected: power.action === 'suspend' }),
          el('option', { value: 'hibernate', text: `Hibernuj${power.hibernate_available ? '' : ' (niedostępne sprzętowo)'}`, selected: power.action === 'hibernate', disabled: !power.hibernate_available }),
          el('option', { value: 'ignore', text: 'Ignoruj (ignore)', selected: power.action === 'ignore' }),
        );
        return el('div', { class: 'card' },
          el('div', { class: 'card-head' },
            el('h3', { class: 'card-title', text: 'Fizyczny przycisk zasilania' }),
            pill(`Aktualnie: ${power.action}`, power.action === 'poweroff' ? 'ok' : 'warn'),
          ),
          el('p', { class: 'card-meta mono', text: `Plik drop-in: ${power.dropin_path} (nie nadpisuje logind.conf)` }),
          power.has_gui_conflict
            ? el('div', { class: 'alert alert-warn' }, `Wykryto inhibitor sesji graficznej przejmujący przycisk zasilania: ${power.gui_inhibitors.join('; ')}`)
            : null,
          el('div', { class: 'field' }, el('label', { text: 'Akcja po naciśnięciu przycisku zasilania' }), pSel),
          el('div', { class: 'btn-row' },
            el('button', {
              type: 'button',
              class: 'btn btn-primary btn-sm',
              text: 'Zapisz konfigurację przycisku',
              onClick: async () => {
                await callBackend('system', 'power-set', { action: pSel.value });
                showToast(`Zapisano HandlePowerKey=${pSel.value}.`, 'ok');
                ctx.refresh();
              },
            }),
          ),
        );
      })(),
    ),
  );

  // System details + Reboot / Poweroff
  const netLines = (sys.network || []).map((n) => `${n.iface}: ${n.address}`).join(' • ') || 'brak';
  const tempLines = (sys.temperatures || []).map((t) => `${t.sensor}: ${t.temp_c} °C`).join(' • ') || 'brak czujników';

  root.append(
    el('div', { class: 'card' },
      el('h3', { class: 'card-title', text: 'Informacje o sprzęcie, sieci i zasilaniu' }),
      el('div', { class: 'grid-kpi' },
        el('div', { class: 'alert' }, el('strong', { text: 'System / Jądro' }), el('span', { text: `${sys.os?.pretty_name || 'Linux'} • ${sys.kernel} (${sys.arch})` })),
        el('div', { class: 'alert' }, el('strong', { text: 'Czas działania' }), el('span', { text: formatUptime(sys.uptime_seconds) })),
        el('div', { class: 'alert' }, el('strong', { text: 'Dysk systemowy (/)' }), el('span', { text: `${formatBytes(sys.root_disk.used_bytes)} / ${formatBytes(sys.root_disk.total_bytes)} (${sys.root_disk.used_percent}%)` })),
        el('div', { class: 'alert' }, el('strong', { text: 'Temperatury' }), el('span', { text: tempLines })),
      ),
      el('p', { class: 'card-meta mono', text: `Adresy sieciowe: ${netLines}` }),
      el('div', { class: 'btn-row' },
        el('button', {
          type: 'button',
          class: 'btn btn-secondary',
          text: 'Uruchom ponownie serwer…',
          onClick: async () => {
            const ok = await confirmDialog({
              title: 'Restart serwera',
              message: `Czy na pewno chcesz ponownie uruchomić serwer ${sys.hostname}?`,
              confirmText: 'Restartuj teraz',
              danger: true,
            });
            if (!ok) return;
            await callBackend('system', 'reboot', { confirmed: true });
            showToast('Zlecono restart serwera.', 'warn');
          },
        }),
        el('button', {
          type: 'button',
          class: 'btn btn-danger',
          text: 'Zamknij serwer…',
          onClick: async () => {
            const ok = await confirmDialog({
              title: 'Zamknięcie serwera',
              message: `Czy na pewno chcesz wyłączyć serwer ${sys.hostname}? Ponowne włączenie będzie wymagało dostępu fizycznego lub Wake-on-LAN.`,
              confirmText: 'Zamknij serwer',
              danger: true,
            });
            if (!ok) return;
            await callBackend('system', 'poweroff', { confirmed: true });
            showToast('Zlecono zamknięcie serwera.', 'warn');
          },
        }),
      ),
    ),
  );
}
