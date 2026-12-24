/**
 * Sekcja 8: Konfigurator strony startowej nginx
 */
import { callBackend } from '../components/api.js';
import { clear, el, pill } from '../components/dom.js';
import {confirmDialog} from '../components/modal.js';
import { showToast } from '../components/toast.js';

export async function renderDashboard(root, ctx) {
  const data = await callBackend('nginx', 'status');
  clear(root);

  const cfg = structuredClone(data.config);

  const enabledCheck = el('input', { type: 'checkbox', checked: Boolean(cfg.enabled) });
  const portInput = el('input', { type: 'number', value: String(cfg.port || 80), min: '1', max: '65535' });
  const nameInput = el('input', { type: 'text', value: cfg.server_name || '' });
  const titleInput = el('input', { type: 'text', value: cfg.title || '' });
  const subInput = el('input', { type: 'text', value: cfg.subtitle || '' });
  const logoInput = el('input', { type: 'text', value: cfg.logo_text || 'S', maxlength: '4' });
  const themeSel = el('select', {},
    el('option', { value: 'system', text: 'Systemowy', selected: cfg.theme === 'system' }),
    el('option', { value: 'light', text: 'Jasny', selected: cfg.theme === 'light' }),
    el('option', {value:'gradient',text:'Gradient',selected:cfg.theme==='gradient'}),
    el('option', { value: 'dark', text: 'Ciemny', selected: cfg.theme === 'dark' }),
  );

  const buttonsList = el('div', { class:'dashboard-items' });

  const preview = el('div', {class:'home-preview'});
  function repaint() {
    preview.dataset.theme = themeSel.value === 'system' ? document.documentElement.dataset.theme : themeSel.value;
    clear(preview);
    preview.append(el('strong',{text:logoInput.value+' · '+nameInput.value}), el('h2',{text:titleInput.value}),
      el('p',{text:subInput.value}), el('div',{class:'home-tiles'}, ...cfg.buttons.filter(btn=>btn.visible!==false).map(btn=>
        el('div',{},el('small',{text:btn.category}),el('strong',{text:btn.name}),el('p',{text:btn.description}),
          el('small',{text:btn.auto_port ? 'Port automatyczny' : btn.local_scheme+' · '+btn.local_port})))));
  }
  for(const field of [nameInput,titleInput,subInput,logoInput,themeSel,buttonsList]) field.addEventListener('input',repaint);
  const renderButtonsEditor = () => {
    clear(buttonsList);
    cfg.buttons.sort((a, b) => Number(a.order || 99) - Number(b.order || 99));
    cfg.buttons.forEach((btn, idx) => {
      const bName = el('input', { type: 'text', value: btn.name || '' });
      const bCat = el('input', { type: 'text', value: btn.category || '' });
      const bDesc = el('input', { type: 'text', value: btn.description || '' });
      const bPort = el('input', { type: 'number', value: String(btn.local_port || 80) });
      const bAuto = el('input',{type:'checkbox',checked:btn.auto_port,disabled:!['immich','seafile','cockpit'].includes(btn.id)});
      bPort.disabled = bAuto.checked;
      const bTab = el('input',{type:'checkbox',checked:btn.new_tab});
      const bPath = el('input',{type:'text',value:btn.local_path || '/'});
      const bProto = el('select',{}, ...['http','https'].map(value => el('option',{value,text:value.toUpperCase(),selected:btn.local_scheme===value})));
      bAuto.addEventListener('input',()=>{btn.auto_port=bAuto.checked; bPort.disabled=bAuto.checked;});
      bTab.addEventListener('input',()=>{btn.new_tab=bTab.checked;});
      bPath.addEventListener('input',()=>{btn.local_path=bPath.value;});
      bProto.addEventListener('input',()=>{btn.local_scheme=bProto.value;});
      const bRoute = el('select',{}, ...[['auto','Automatycznie'],['local','Lokalnie'],['tailscale','Tailscale'],['custom','Własny adres URL']].map(([value,text])=>el('option',{value,text,selected:(btn.route || 'auto')===value})));
      bRoute.addEventListener('change',()=>{btn.route=bRoute.value;});
      const bRemote = el('input', { type: 'text', value: btn.remote_url || '', placeholder: 'https://host.ts.net:8443 (opcjonalny)' });
      const bIcon = el('select', {},
        ...['folder', 'photo', 'terminal', 'globe', 'server', 'shield'].map((ic) =>
          el('option', { value: ic, text: ic, selected: btn.icon === ic }),
        ),
      );
      const bVis = el('input', { type: 'checkbox', checked: btn.visible !== false });

      bName.addEventListener('input', () => { btn.name = bName.value; });
      bCat.addEventListener('input', () => { btn.category = bCat.value; });
      bDesc.addEventListener('input', () => { btn.description = bDesc.value; });
      bPort.addEventListener('input', () => { btn.local_port = Number(bPort.value); });
      bRemote.addEventListener('input', () => { btn.remote_url = bRemote.value.trim(); });
      bIcon.addEventListener('change', () => { btn.icon = bIcon.value; });
      bVis.addEventListener('change', () => { btn.visible = bVis.checked; });

      buttonsList.append(
        el('div', { class: 'alert' },
          el('div', { class: 'card-head' },
            el('strong', { text: `#${idx + 1} ${btn.name}` }),
            el('div', { class: 'btn-row' },
              el('label', { class: 'toggle-row' }, bVis, el('span', { text: 'Widoczny' })),
              idx > 0
                ? el('button', { type: 'button', class: 'btn btn-ghost btn-sm', text: '↑', onClick: () => { const prev = cfg.buttons[idx - 1]; const tmp = prev.order; prev.order = btn.order; btn.order = tmp; renderButtonsEditor(); } })
                : null,
              el('button', { type: 'button', class: 'btn btn-danger btn-sm', text: 'Usuń', onClick: () => { cfg.buttons.splice(idx, 1); renderButtonsEditor(); } }),
            ),
          ),
          el('div', { class: 'form-grid' },
            el('div', { class: 'field' }, el('label', { text: 'Nazwa przycisku' }), bName),
            el('div', { class: 'field' }, el('label', { text: 'Kategoria' }), bCat),
            el('div', { class: 'field' }, el('label', { text: 'Opis' }), bDesc),
            el('label',{class:'field'},'Port lokalny',bPort),
            el('label',{class:'field'},'Protokół',bProto),
            el('label',{class:'field'},'Ścieżka',bPath),
            !bAuto.disabled ? el('label',{class:'toggle-row'},bAuto,'Automatycznie wykrywaj port') : null,
            el('label',{class:'toggle-row'},bTab,'Otwórz w nowej karcie'),
            el('div', { class: 'field' }, el('label', { text: 'Ikona' }), bIcon),
            el('label',{class:'field'},'Sposób połączenia',bRoute),
            el('label',{class:'field'},'Adres Tailscale Serve lub własny URL',bRemote),
          ),
        ),
      );
    });
    repaint();
  };
  renderButtonsEditor();

  root.append(
    el('div', { class: 'card' },
      el('div', { class: 'card-head' },
        el('h3', { class: 'card-title', text: 'Konfiguracja strony startowej nginx' }),
        pill(!data.nginx_installed ? 'Brak nginx' : data.nginx_running ? 'nginx działa' : 'nginx zatrzymany', data.nginx_running ? 'ok' : 'warn'),
      ),
      el('div', { class: 'btn-row' },
        el('button', {
          type: 'button',
          class: 'btn btn-primary',
          text: !data.nginx_installed ? 'Zainstaluj nginx i stronę' : data.published ? 'Zapisz i opublikuj' : 'Zainstaluj stronę startową',
          onClick: async () => {
            try {
              const request = {
                enabled: enabledCheck.checked,
                port: Number(portInput.value),
                server_name: nameInput.value.trim(),
                title: titleInput.value.trim(),
                subtitle: subInput.value.trim(),
                logo_text: logoInput.value.trim() || 'S',
                theme: themeSel.value,
                buttons: cfg.buttons,
              };
              if (data.legacy_site && request.enabled && request.port===80) {
                if (!await confirmDialog({title:'Poprzednia strona Lenovo',message:'Wyłączyć oryginalną witrynę lenovo-panel i opublikować nową stronę na porcie 80? Pozostałe witryny pozostaną aktywne.',confirmText:'Przełącz stronę'})) return;
                request.replace_legacy=true;
              }
              if (!data.nginx_installed) {
                if (!request.enabled) return showToast('Zaznacz włączenie strony przed instalacją nginx.', 'warn');
                if (!await confirmDialog({title:'Instalacja nginx', message:'Pobrać nginx przez APT, sprawdzić konfigurację i opublikować stronę na porcie ' + request.port + '?',confirmText:'Pobierz i zainstaluj'})) return;
                return ctx.runJob('nginx','install',request,'Instalacja nginx');
              }
              await callBackend('nginx','save',request);
              showToast('Zapisano ustawienia strony startowej.', 'ok');
              ctx.refresh();
            } catch (err) {
              showToast(err.message, 'error');
            }
          },
        }),
        el('button', {
          type: 'button',
          class: 'btn btn-ghost',
          text: 'Przywróć ustawienia domyślne', disabled:!data.nginx_installed,
          onClick: async () => {
            if (!await confirmDialog({title:'Ustawienia domyślne',message:'Zastąpić bieżącą stronę i listę przycisków domyślną konfiguracją?'})) return;
            try { await callBackend('nginx', 'save', { reset_defaults: true }); }
            catch(err) { return showToast(err.message,'error'); }
            showToast('Przywrócono domyślną stronę startową.', 'ok');
            ctx.refresh();
          },
        }),
        data.published && cfg.enabled ? el('a', {
          class: 'btn btn-secondary',
          href: `http://${window.location.hostname}:${cfg.port || 80}`,
          target: '_blank',
          rel: 'noopener noreferrer',
          text: 'Otwórz stronę startową ↗',
        }) : null,
      ),
      data.legacy_site ? el('div',{class:'alert alert-warn',text:'Wykryto oryginalną stronę Lenovo. Przy publikacji na porcie 80 możesz przełączyć jej adres na nowy portal. Pliki starej strony pozostaną na dysku.'}) : null,
      el('label', { class: 'toggle-row' }, enabledCheck, el('span', { text: 'Włącz stronę na wybranym porcie nginx' })),
      el('div', { class: 'form-grid' },
        el('div', { class: 'field' }, el('label', { text: 'Nazwa serwera' }), nameInput),
        el('div', { class: 'field' }, el('label', { text: 'Tytuł powitalny' }), titleInput),
        el('div', { class: 'field' }, el('label', { text: 'Opis' }), subInput),
        el('div', { class: 'field' }, el('label', { text: 'Logo (1–4 znaki)' }), logoInput),
        el('div', { class: 'field' }, el('label', { text: 'Port nginx' }), portInput),
        el('div', { class: 'field' }, el('label', { text: 'Domyślny motyw' }), themeSel),
      ),
    ),
    el('div', { class: 'card' },
      el('div', { class: 'card-head' },
        el('h3', { class: 'card-title', text: 'Przyciski aplikacji i dynamiczne adresy (LAN / Tailscale)' }),
        el('button', {
          type: 'button',
          class: 'btn btn-secondary btn-sm',
          text: '+ Dodaj usługę',
          onClick: () => {
            buttonsList.closest('details').open=true;
            cfg.buttons.push({
              id: `app-${Date.now()}`,
              name: 'Nowa usługa',
              category: 'APLIKACJA',
              description: 'Opis usługi',
              icon: 'globe',
              local_port: 8000,
              local_scheme: 'http',
              local_path: '/',
              remote_url: '',
              visible: true,
              order: cfg.buttons.length + 1,
            });
            renderButtonsEditor();
          },
        }),
      ),
      el('p',{class:'card-meta',text:'Tryb automatyczny używa bieżącego hosta i portu usługi. Przy wejściu przez HTTPS Tailscale użyje adresu zdalnego lub wykrytej trasy Serve.'}),
      el('details',{},el('summary',{text:'Edytuj przyciski i adresy'}), buttonsList),
      el('h3',{class:'card-title',text:'Podgląd układu'}),
      el('div',{class:'btn-row'}, ...[['Komputer','desktop'],['Tablet','tablet'],['Telefon','phone']].map(([label,size])=>
        el('button',{class:'btn btn-secondary btn-sm',type:'button',text:label,onClick:()=>{preview.dataset.size=size;}}))),
      preview,

    ),
  );
}
