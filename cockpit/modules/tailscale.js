/**
 * Sekcja 7: Tailscale (demon vs logowanie, peery, diagnostyka, Usługi Tailscale Serve)
 */
import { callBackend } from '../components/api.js';
import { clear, copyText, el, pill } from '../components/dom.js';
import { confirmDialog, showLogDialog } from '../components/modal.js';
import { showToast } from '../components/toast.js';

export async function renderTailscale(root, ctx) {
  const data = await callBackend('tailscale', 'status');
  clear(root);

  const daemon = data.daemon || {};
  const autoCheck = el('input', { type: 'checkbox', checked: Boolean(daemon.autostart), disabled: !data.installed });
  autoCheck.addEventListener('change', async () => {
    await callBackend('tailscale', autoCheck.checked ? 'autostart-on' : 'autostart-off');
    showToast(`Autostart Tailscale: ${autoCheck.checked ? 'Włączony' : 'Wyłączony'}.`, 'ok');
    ctx.refresh();
  });

  root.append(
    el('div', { class: 'card' },
      el('div', { class: 'card-head' },
        el('div', {},
          el('h3', { class: 'card-title', text: 'Tailscale — prywatna sieć zdalna' }),
          el('p', { class: 'card-meta', text: `Wersja: ${data.version || '—'} • Host: ${data.hostname || '—'}` }),
        ),
        el('div', { class: 'btn-row' },
          pill(`Demon: ${daemon.running ? 'Działa' : 'Zatrzymany'}`, daemon.running ? 'ok' : 'warn'),
          pill(`Tailnet: ${data.connected ? 'Połączony' : data.backend_state}`, data.connected ? 'ok' : 'warn'),
        ),
      ),
      el('div', { class: 'grid-kpi' },
        el('div', { class: 'alert' },
          el('strong', { text: 'IPv4 Tailscale' }),
          el('span', { class: 'mono', text: data.ipv4 || '—' }),
          data.ipv4 ? el('button', { type: 'button', class: 'btn btn-ghost btn-sm', text: 'Kopiuj', onClick: () => copyText(data.ipv4).then(() => showToast('Skopiowano IPv4.', 'ok')) }) : null,
        ),
        el('div', { class: 'alert' },
          el('strong', { text: 'MagicDNS' }),
          el('span', { class: 'mono', text: data.magic_dns || '—' }),
          data.magic_dns ? el('button', { type: 'button', class: 'btn btn-ghost btn-sm', text: 'Kopiuj', onClick: () => copyText(data.magic_dns).then(() => showToast('Skopiowano MagicDNS.', 'ok')) }) : null,
        ),
        el('div', { class: 'alert' },
          el('strong', { text: 'IPv6' }),
          el('span', { class: 'mono', text: data.ipv6 || '—' }),
        ),
      ),
      el('label', { class: 'toggle-row' }, autoCheck, el('span', { text: 'Autostart demona tailscaled (zatrzymanie usługi nie wylogowuje konta)' })),
      el('div', { class: 'btn-row' },
        !data.installed
          ? el('button', { type: 'button', class: 'btn btn-primary', text: 'Zainstaluj Tailscale', onClick: () => ctx.runJob('tailscale', 'install', {}, 'Instalacja Tailscale') })
          : [
              el('button', { type: 'button', class: 'btn btn-primary btn-sm', disabled: daemon.running, text: 'Uruchom demon', onClick: async () => { await callBackend('tailscale', 'start'); ctx.refresh(); } }),
              el('button', { type: 'button', class: 'btn btn-secondary btn-sm', disabled: !daemon.running, text: 'Zatrzymaj demon', onClick: async () => { await callBackend('tailscale', 'stop'); ctx.refresh(); } }),
              el('button', { type: 'button', class: 'btn btn-secondary btn-sm', text: 'Restart', onClick: async () => { await callBackend('tailscale', 'restart'); ctx.refresh(); } }),
              el('button', {
                type: 'button',
                class: 'btn btn-primary btn-sm',
                text: 'Zaloguj do Tailscale',
                onClick: async () => {
                  const res = await callBackend('tailscale', 'login');
                  if (res.auth_url) {
                    showLogDialog('Logowanie do Tailscale — otwórz link w przeglądarce', `${res.auth_url}\n\n${res.output || ''}`);
                  } else {
                    showToast(res.connected ? 'Urządzenie jest już połączone.' : (res.output || 'Sprawdź status logowania.'), 'ok');
                  }
                  ctx.refresh();
                },
              }),
              el('button', {
                type: 'button',
                class: 'btn btn-danger btn-sm',
                disabled: !data.logged_in,
                text: 'Wyloguj',
                onClick: async () => {
                  const ok = await confirmDialog({ title: 'Wylogowanie z Tailscale', message: 'Wylogować serwer z sieci tailnet?', confirmText: 'Wyloguj', danger: true });
                  if (!ok) return;
                  await callBackend('tailscale', 'logout');
                  ctx.refresh();
                },
              }),
              el('button', { type: 'button', class: 'btn btn-secondary btn-sm', text: 'Aktualizuj pakiet', onClick: () => ctx.runJob('tailscale', 'update', {}, 'Aktualizacja Tailscale') }),
              el('button', { type: 'button', class: 'btn btn-ghost btn-sm', text: 'Diagnostyka (netcheck)', onClick: async () => { const r = await callBackend('tailscale', 'netcheck'); showLogDialog('Tailscale netcheck', r.output); } }),
              el('button', { type: 'button', class: 'btn btn-ghost btn-sm', text: 'Logi', onClick: async () => { const r = await callBackend('tailscale', 'logs'); showLogDialog('Logi tailscaled', r.logs); } }),
            ],
      ),
    ),
  );

  // Tailscale Serve Services section ("Usługi")
  const serveRows = (data.managed_services || []).map((svc) => {
    const addr = data.magic_dns
      ? `${svc.protocol}://${data.magic_dns}:${svc.tailscale_port}${svc.url_path || ''}`
      : `${svc.protocol}://:${svc.tailscale_port}${svc.url_path || ''}`;
    return el('tr', {},
      el('td', { text: svc.name }),
      el('td', {}, pill(svc.protocol.toUpperCase())),
      el('td', { class: 'mono', text: `${svc.tailscale_port} → ${svc.local_host || '127.0.0.1'}:${svc.local_port}${svc.url_path || ''}` }),
      el('td', {}, pill(svc.enabled ? 'Aktywna' : 'Wyłączona', svc.enabled ? 'ok' : '')),
      el('td', {},
        el('div', { class: 'btn-row' },
          el('button', { type: 'button', class: 'btn btn-ghost btn-sm', text: 'Kopiuj adres', onClick: () => copyText(addr).then(() => showToast(`Skopiowano ${addr}`, 'ok')) }),
          el('button', {
            type: 'button',
            class: 'btn btn-secondary btn-sm',
            text: svc.enabled ? 'Wyłącz' : 'Włącz',
            onClick: async () => {
              await callBackend('tailscale', 'serve-save', { ...svc, enabled: !svc.enabled });
              ctx.refresh();
            },
          }),
          el('button', {
            type: 'button',
            class: 'btn btn-danger btn-sm',
            text: 'Usuń',
            onClick: async () => {
              await callBackend('tailscale', 'serve-remove', { protocol: svc.protocol, tailscale_port: svc.tailscale_port, url_path: svc.url_path || '' });
              showToast(`Usunięto usługę ${svc.name}.`, 'ok');
              ctx.refresh();
            },
          }),
        ),
      ),
    );
  });

  const fName = el('input', { type: 'text', placeholder: 'np. Seafile + OnlyOffice' });
  const fProto = el('select', {},
    el('option', { value: 'https', text: 'HTTPS (zalecane — certyfikat Tailscale)' }),
    el('option', { value: 'http', text: 'HTTP' }),
    el('option', { value: 'tcp', text: 'TCP' }),
  );
  const fTsPort = el('input', { type: 'number', value: '8443', min: '1', max: '65535' });
  const fLocalPort = el('input', { type: 'number', value: '8080', min: '1', max: '65535' });
  const fLocalHost = el('input', { type: 'text', value: '127.0.0.1' });
  const fPath = el('input', { type: 'text', placeholder: 'opcjonalnie np. /onlyoffice' });

  root.append(
    el('div', { class: 'card' },
      el('div', { class: 'card-head' },
        el('h3', { class: 'card-title', text: 'Usługi (Tailscale Serve — prywatny dostęp w tailnecie)' }),
        data.external_serve_ports?.length
          ? pill(`Zewnętrzne reguły na portach: ${data.external_serve_ports.join(', ')} (chronione)`, 'warn')
          : null,
      ),
      el('div', { class: 'table-wrap' },
        el('table', {},
          el('thead', {}, el('tr', {},
            el('th', { text: 'Nazwa usługi' }),
            el('th', { text: 'Typ' }),
            el('th', { text: 'Przekierowanie' }),
            el('th', { text: 'Status' }),
            el('th', { text: 'Akcje' }),
          )),
          el('tbody', {}, ...(serveRows.length ? serveRows : [el('tr', {}, el('td', { colspan: 5, text: 'Brak skonfigurowanych usług Tailscale Serve.' }))])),
        ),
      ),
      el('div', { class: 'form-grid' },
        el('div', { class: 'field' }, el('label', { text: 'Nazwa usługi' }), fName),
        el('div', { class: 'field' }, el('label', { text: 'Typ' }), fProto),
        el('div', { class: 'field' }, el('label', { text: 'Port Tailscale' }), fTsPort),
        el('div', { class: 'field' }, el('label', { text: 'Lokalny port' }), fLocalPort),
        el('div', { class: 'field' }, el('label', { text: 'Lokalny adres docelowy' }), fLocalHost),
        el('div', { class: 'field' }, el('label', { text: 'Ścieżka URL (opcjonalna)' }), fPath),
      ),
      el('div', { class: 'btn-row' },
        el('button', {
          type: 'button',
          class: 'btn btn-primary btn-sm',
          text: 'Dodaj usługę',
          onClick: async () => {
            try {
              await callBackend('tailscale', 'serve-save', {
                name: fName.value.trim(),
                protocol: fProto.value,
                tailscale_port: Number(fTsPort.value),
                local_port: Number(fLocalPort.value),
                local_host: fLocalHost.value.trim() || '127.0.0.1',
                url_path: fPath.value.trim(),
                enabled: true,
              });
              fName.value = '';
              showToast('Dodano usługę Tailscale Serve.', 'ok');
              ctx.refresh();
            } catch (err) {
              showToast(err.message, 'error');
            }
          },
        }),
      ),
    ),
  );

  // Tailnet peers table
  const peerRows = (data.peers || []).map((p) =>
    el('tr', {},
      el('td', { text: p.hostname }),
      el('td', { class: 'mono', text: p.dns_name || '—' }),
      el('td', { class: 'mono', text: (p.ips || []).join(', ') }),
      el('td', { text: p.os || '—' }),
      el('td', {}, pill(p.online ? 'Online' : 'Offline', p.online ? 'ok' : '')),
    ),
  );
  root.append(
    el('div', { class: 'card' },
      el('h3', { class: 'card-title', text: 'Urządzenia w tailnecie' }),
      el('div', { class: 'table-wrap' },
        el('table', {},
          el('thead', {}, el('tr', {},
            el('th', { text: 'Urządzenie' }),
            el('th', { text: 'MagicDNS' }),
            el('th', { text: 'Adresy IP' }),
            el('th', { text: 'System' }),
            el('th', { text: 'Stan' }),
          )),
          el('tbody', {}, ...(peerRows.length ? peerRows : [el('tr', {}, el('td', { colspan: 5, text: 'Brak innych urządzeń lub brak połączenia.' }))])),
        ),
      ),
    ),
  );
}
