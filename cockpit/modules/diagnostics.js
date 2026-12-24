/**
 * Sekcja 11: Diagnostyka i logi (Doctor, integracja Seafile↔OnlyOffice, historia zadań)
 */
import { callBackend } from '../components/api.js';
import { clear, el, pill } from '../components/dom.js';
import { showLogDialog } from '../components/modal.js';

export async function renderDiagnostics(root) {
  const [doctor, jobsData] = await Promise.all([
    callBackend('diagnostics', 'doctor'),
    callBackend('jobs', 'list', { limit: 25 }),
  ]);
  clear(root);

  const sum = doctor.summary;
  root.append(
    el('div', { class: `alert ${doctor.ok ? 'alert-ok' : 'alert-danger'}` },
      el('strong', { text: `Diagnostyka systemu (Doctor): ${sum.passed}/${sum.total} testów OK • ostrzeżeń: ${sum.warnings} • błędów: ${sum.errors}` }),
    ),
  );

  const checkRows = (doctor.checks || []).map((c) =>
    el('tr', {},
      el('td', { class: 'mono', text: c.category }),
      el('td', { text: c.name }),
      el('td', {}, pill(c.ok ? 'OK' : c.status.toUpperCase(), c.ok ? 'ok' : c.status === 'warning' ? 'warn' : 'danger')),
      el('td', { text: c.detail }),
    ),
  );

  root.append(
    el('div', { class: 'card' },
      el('div', { class: 'card-head' },
        el('h3', { class: 'card-title', text: 'Kontrole zdrowia serwera' }),
        el('button', {
          type: 'button',
          class: 'btn btn-secondary btn-sm',
          text: 'Sprawdź integrację Seafile ↔ OnlyOffice',
          onClick: async () => {
            const oo = await callBackend('seafile', 'diagnose-onlyoffice');
            const lines = oo.checks.map((c) => `${c.ok ? '[OK]' : '[BŁĄD]'} ${c.label}\n  Szczegóły: ${c.detail}${c.ok ? '' : `\n  Naprawa: ${c.remediation}`}`).join('\n\n');
            showLogDialog('Diagnostyka integracji Seafile ↔ OnlyOffice', lines);
          },
        }),
      ),
      el('div', { class: 'table-wrap' },
        el('table', {},
          el('thead', {}, el('tr', {},
            el('th', { text: 'Moduł' }),
            el('th', { text: 'Test' }),
            el('th', { text: 'Wynik' }),
            el('th', { text: 'Szczegóły' }),
          )),
          el('tbody', {}, ...checkRows),
        ),
      ),
    ),
  );

  const jobRows = (jobsData.jobs || []).map((j) =>
    el('tr', {},
      el('td', { class: 'mono', text: `${j.module}.${j.action}` }),
      el('td', {}, pill(j.state, j.state === 'done' ? 'ok' : j.state === 'error' ? 'danger' : 'warn')),
      el('td', { text: `${j.percent ?? 0}%` }),
      el('td', { text: j.message || '—' }),
      el('td', { class: 'mono', text: j.updated_at || j.created_at || '—' }),
      el('td', {},
        el('button', {
          type: 'button',
          class: 'btn btn-ghost btn-sm',
          text: 'Dziennik',
          onClick: async () => {
            const full = await callBackend('jobs', 'get', undefined, { extraArgs: [j.job_id] });
            showLogDialog(`Zadanie ${j.module}.${j.action} (${j.job_id.slice(0, 8)})`, full.log || full.message);
          },
        }),
      ),
    ),
  );

  root.append(
    el('div', { class: 'card' },
      el('h3', { class: 'card-title', text: 'Historia zadań długotrwałych (systemd-run)' }),
      el('p', { class: 'card-meta', text: 'Zadania działają niezależnie od otwartej karty przeglądarki. Sekrety są automatycznie maskowane.' }),
      el('div', { class: 'table-wrap' },
        el('table', {},
          el('thead', {}, el('tr', {},
            el('th', { text: 'Operacja' }),
            el('th', { text: 'Stan' }),
            el('th', { text: 'Postęp' }),
            el('th', { text: 'Komunikat' }),
            el('th', { text: 'Aktualizacja' }),
            el('th', { text: 'Logi' }),
          )),
          el('tbody', {}, ...(jobRows.length ? jobRows : [el('tr', {}, el('td', { colspan: 6, text: 'Brak zapisanych zadań.' }))])),
        ),
      ),
    ),
  );
}
