/**
 * Sekcja 2: Konfigurator pierwszego uruchomienia i Kreator odzyskiwania po reinstalacji Debiana
 */
import { callBackend } from '../components/api.js';
import { clear, el, formatBytes, pill } from '../components/dom.js';
import { showToast } from '../components/toast.js';

const WIZARD_STEPS = [
  { id: 'os', label: '1. System operacyjny i zasoby', target: 'system', required: true },
  { id: 'internet', label: '2. Połączenie internetowe i zależności', target: 'diagnostics', required: false },
  { id: 'docker', label: '3. Docker i Compose (automatycznie z aplikacją)', target: 'docker', required: false },
  { id: 'storage', label: '4. Dysk systemowy lub osobny dysk danych', target: 'storage', required: true },
  { id: 'dashboard', label: '5. nginx i strona startowa', target: 'dashboard', required: false },
  { id: 'apps', label: '6. Instalacja lub odzyskanie Immich i Seafile z OnlyOffice', target: 'apps', required: false },
  { id: 'samba', label: '7. Samba i użytkownicy', target: 'samba', required: false },
  { id: 'tailscale', label: '8. Tailscale i zdalny dostęp HTTPS', target: 'tailscale', required: false },
  { id: 'boot', label: '9. Tryb uruchamiania systemu (GUI/CLI)', target: 'system', required: false },
  { id: 'power', label: '10. Przycisk zasilania (poweroff)', target: 'system', required: false },
  { id:'ssh',label:'11. Dostęp administracyjny SSH',target:'ssh',required:false },
];

export async function renderWizard(root, ctx) {
  const state = await callBackend('wizard', 'detect');
  clear(root);

  const modeLabels = {
    fresh_install: 'Zalecany tryb: Nowa instalacja serwera',
    import_existing: 'Zalecany tryb: Wykryto istniejące kontenery — tryb importu',
    recovery_after_reinstall: 'Zalecany tryb: Wykryto dane na dysku — Odzyskiwanie po reinstalacji Debiana',
  };

  const modeTone = state.recommended_mode === 'recovery_after_reinstall' ? 'alert-warn' : 'alert-ok';
  root.append(
    el('div', { class: `alert ${modeTone}` },
      el('strong', { text: modeLabels[state.recommended_mode] || state.recommended_mode }),
      el('span', {
        text: `System: ${state.system.os?.pretty_name || 'Linux'} (${state.system.arch}) • RAM: ${formatBytes(state.system.memory.total_bytes)} • Internet: ${state.internet_online ? 'Dostępny' : 'Offline'} • Brakujące pakiety: ${state.missing_dependencies.join(', ') || 'brak'}`,
      }),
    ),
  );

  // Recovery panel when existing data is detected
  const rec = state.recovery;
  if (rec?.ready && (rec.apps?.immich?.data_found || rec.apps?.seafile?.data_found || rec.portable_config_found)) {
    const recCard = el('div', { class: 'card' },
      el('div', { class: 'card-head' },
        el('h3', { class: 'card-title', text: 'Kreator odzyskiwania po reinstalacji Debiana' }),
        pill(rec.portable_config_found ? 'Znaleziono .server-manager' : 'Wykryto surowe katalogi danych', 'warn'),
      ),
      el('p', { class: 'card-meta', text: rec.warning }),
      el('div', { class: 'grid-2' },
        el('div', { class: 'alert' },
          el('strong', { text: 'Immich' }),
          el('span', { text: rec.apps.immich.data_found ? `Dane znalezione • PostgreSQL: ${rec.apps.immich.detected_pg_version || 'nieznany'} • Wersja zapisana: ${rec.apps.immich.recorded_app_version || 'brak'}` : 'Brak danych Immich na dysku.' }),
          rec.apps.immich.missing_requirements?.length
            ? el('span', { text: 'Braki: ' + rec.apps.immich.missing_requirements.join(' ') })
            : null,
        ),
        el('div', { class: 'alert' },
          el('strong', { text: 'Seafile + OnlyOffice' }),
          el('span', { text: rec.apps.seafile.data_found ? `Seafile ${rec.apps.seafile.recorded_app_version || '—'} • MariaDB ${rec.apps.seafile.detected_mariadb_version || '—'} • OnlyOffice ${rec.apps.seafile.recorded_onlyoffice_version || '—'}` : 'Brak danych Seafile na dysku.' }),
          rec.apps.seafile.missing_requirements?.length
            ? el('span', { text: 'Braki: ' + rec.apps.seafile.missing_requirements.join(' ') })
            : null,
        ),
      ),
      el('div', { class: 'btn-row' },
        rec.portable_config_found
          ? el('button', {
              type: 'button',
              class: 'btn btn-primary',
              text: 'Przywróć przenośną konfigurację (.server-manager)',
              onClick: async () => {
                await callBackend('storage', 'recovery-restore-settings', { dashboard: true, samba: true, tailscale: true });
                showToast('Przywrócono konfigurację przenośną z dysku danych.', 'ok');
                ctx.refresh();
              },
            })
          : null,
        el('button', { type: 'button', class: 'btn btn-secondary', text: 'Odzyskaj aplikacje w module Aplikacje', onClick: () => ctx.navigate('apps') }),
      ),
    );
    root.append(recCard);
  }

  // Interactive 11-step checklist with skip & jump
  const completed = new Set(state.wizard?.completed_steps || []);
  const skipped = new Set(state.wizard?.skipped_steps || []);

  // Auto-detect already satisfied steps
  if (state.docker?.running && state.docker?.compose_v2) completed.add('docker');
  if (state.storage?.guard?.ok) completed.add('storage');
  if (state.samba_installed) completed.add('samba');
  if (state.tailscale_installed) completed.add('tailscale');
  if (state.ssh_installed) completed.add('ssh');
  if (state.dashboard_published) completed.add('dashboard');

  const saveProgress = async () => {
    await callBackend('wizard', 'progress', {
      completed_steps: [...completed],
      skipped_steps: [...skipped],
      last_mode: state.recommended_mode,
    });
    ctx.refresh();
  };

  const stepNodes = WIZARD_STEPS.map((step) => {
    const isDone = completed.has(step.id);
    const isSkip = skipped.has(step.id);
    return el('div', { class: `step-item ${isDone ? 'done' : ''} ${isSkip ? 'skipped' : ''}`.trim() },
      el('div', { class: 'card-head' },
        el('strong', { text: step.label }),
        pill(isDone ? 'Gotowe' : isSkip ? 'Pominięto' : 'Do wykonania', isDone ? 'ok' : isSkip ? '' : 'warn'),
      ),
      el('div', { class: 'btn-row' },
        el('button', { type: 'button', class: 'btn btn-primary btn-sm', text: 'Konfiguruj', onClick: () => ctx.navigate(step.target) }),
        !step.required && !isDone
          ? el('button', {
              type: 'button',
              class: 'btn btn-ghost btn-sm',
              text: isSkip ? 'Przywróć' : 'Pomiń etap',
              onClick: async () => {
                if (isSkip) skipped.delete(step.id);
                else skipped.add(step.id);
                await saveProgress();
              },
            })
          : null,
        !isDone
          ? el('button', {
              type: 'button',
              class: 'btn btn-secondary btn-sm',
              text: 'Oznacz jako gotowe',
              onClick: async () => {
                skipped.delete(step.id);
                completed.add(step.id);
                await saveProgress();
              },
            })
          : null,
      ),
    );
  });

  root.append(
    el('div', { class: 'card' },
      el('div', { class: 'card-head' },
        el('h3', { class: 'card-title', text: 'Etapy konfiguracji serwera' }),
        el('button', {
          type: 'button',
          class: 'btn btn-secondary btn-sm',
          text: 'Zakończ kreator',
          onClick: async () => {
            await callBackend('wizard', 'progress', { completed: true, completed_steps: [...completed], skipped_steps: [...skipped] });
            showToast('Zapisano stan konfiguratora. Zawsze możesz tu wrócić.', 'ok');
          },
        }),
      ),
      el('div', { class: 'step-list' }, ...stepNodes),
    ),
  );
}
