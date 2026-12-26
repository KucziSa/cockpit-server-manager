/**
 * Sekcja 4: Aplikacje (Immich oraz Seafile + OnlyOffice)
 * Niezależny autostart, 9-stanowa diagnostyka, instalacja, aktualizacje, 3-trybowe odinstalowanie.
 */
import {secretFields, importSeafileEnv} from './seafile-recovery.js';
import {dataDiskCard} from '../components/data-disk.js';
import { callBackend } from '../components/api.js';
import { clear, el, pill } from '../components/dom.js';
import { migrationCard, recoveryCard, setupImmich } from './immich.js';
import { t } from '../components/i18n.js';
import { confirmDialog, showLogDialog } from '../components/modal.js';
import { askFields } from '../components/forms.js';
import { showToast } from '../components/toast.js';

export function composeUpdateButton(id, app, ctx) {
  const name = id === 'immich' ? 'Immich' : 'Seafile';
  const project = app.existing;
  return el('button', {type:'button', class:'btn btn-primary btn-sm',
    text:'Aktualizuj ' + name, disabled:!project?.supported || !app.storage_ok,
    title:project?.reason || (!app.storage_ok ? 'Sprawdź dysk danych' : 'Pobierz obrazy według konfiguracji Compose'),
    onClick:async () => {
      const mode = project.running ? 'Usługa może być chwilowo niedostępna.' : 'Usługa pozostanie wyłączona.';
      const ok = await confirmDialog({title:'Aktualizacja ' + name,
        message:'Pobrać obrazy z kanału ' + project.channel + '? ' + mode +
          ' Panel zapisze kopię konfiguracji. Przed aktualizacją sprawdź kopię plików i baz danych.',
        confirmText:'Pobierz i aktualizuj'});
      if (ok) await ctx.runJob(id, 'update', {existing:true, confirmed:true}, 'Aktualizacja ' + name);
    }});
}

function logButton(name, label) {
  return el('button', {type:'button', class:'btn btn-ghost btn-sm', text:'Logi',
    disabled:!name, title:'Logi kontenera ' + label, onClick: async () => {
      try {
        const res = await callBackend('docker', 'logs', {name, tail:250});
        showLogDialog('Logi · ' + label, res.logs);
      } catch (err) {
        showToast(err.message, 'error');
      }
    }});
}

function containerTable(app) {
  const rows = app.containers.map(c => el('tr', {},
    el('td', {text:c.name}), el('td', {class:'mono', text:c.image}),
    el('td', {}, pill(c.running ? 'Działa' : c.status, c.running ? 'ok' : '')),
    el('td', {text:c.cpu_percent || '—'}), el('td', {text:c.mem_usage || '—'}),
    el('td', {}, logButton(c.name, c.name))));
  return el('section', {class:'card'},
    el('h3', {class:'card-title', text:'Kontenery i logi'}),
    el('div', {class:'table-wrap'}, el('table', {},
      el('thead', {}, el('tr', {}, ...['Kontener','Obraz Docker','Stan','CPU','RAM','Dziennik'].map(text => el('th',{text})))),
      el('tbody', {}, ...rows))));
}

export async function renderApps(root, ctx, selected = null) {
  const data = await callBackend('apps', 'list');
  clear(root);

  const chooseDisk=data.system_disk && !data.apps.some(a=>a.external || a.installed || a.unit_loaded);
  if (chooseDisk) root.append(dataDiskCard(data.system_disk,ctx));
  if (selected) {
    const app = data.apps.find(a => a.app === selected);
    if (!app) throw new Error('Nie udało się odczytać danych aplikacji.');
    root.append(buildAppCard(app, data.immich_hwaccel, ctx, true));
    if (selected==='immich' && app.installed && app.install_state!=='recovery_needed') root.append(migrationCard(app,ctx));
    root.append(recoveryCard(app,ctx));
    if (app.containers?.length) root.append(containerTable(app));
    return;
  }
  const cards = (data.apps || []).map((app) => buildAppCard(app, data.immich_hwaccel, ctx));
  root.append(el('div', { class: 'grid-2' }, ...cards));
}

function buildAppCard(app, hwaccelInfo, ctx, detail = false) {
  const isRunning = app.runtime_state === 'running' || app.runtime_state === 'starting';
  const stateTone = app.install_state === 'running' ? 'ok' : app.install_state === 'storage_unavailable' || app.install_state === 'repair_needed' ? 'danger' : 'warn';

  // Independent autostart toggle
  const autostartCheck = el('input', { type: 'checkbox', checked: Boolean(app.autostart), disabled: !app.unit_loaded || app.external });
  autostartCheck.addEventListener('change', async () => {
    const desired = autostartCheck.checked;
    autostartCheck.disabled = true;
    try {
      await callBackend('apps', 'autostart', { app: app.app, enabled: desired });
      showToast(`Autostart ${app.display_name}: ${desired ? 'Włączony' : 'Wyłączony'} (bieżący stan bez zmian).`, 'ok');
      ctx.refresh();
    } catch (err) {
      autostartCheck.checked = !desired;
      showToast(err.message, 'error');
    } finally {
      autostartCheck.disabled = false;
    }
  });

  const actions = el('div', { class: 'btn-row' });

  if (!app.storage_ok && !app.installed && !app.external) {
    actions.append(el('button',{type:'button',class:'btn btn-secondary btn-sm',text:'Sprawdź dyski',
      onClick:()=>ctx.navigate('storage')}));
  } else if (app.external) {
    autostartCheck.disabled = true;
    const project = app.existing;
    actions.append(el('div', {class:'app-update-guide'},
      el('strong', {text:project?.supported ? 'Kanał aktualizacji · ' + project.channel : 'Sprawdź projekt'}),
      el('span', {text:project?.supported
        ? 'Pobieranie według tagów w ' + project.directory + '. Bazy i ustawienia autostartu pozostaną bez zmian.'
        : project?.reason || 'Nie rozpoznano projektu Compose.'})));
    actions.append(composeUpdateButton(app.app, app, ctx));
  } else if (!app.installed || app.install_state === 'not_installed_data_found' || app.install_state === 'recovery_needed') {
    const isRecovery = app.install_state === 'not_installed_data_found' || app.install_state === 'recovery_needed';
    const sf=app.app==='seafile' && isRecovery;
    const hint=app.setup || {};
    const versionLabel='Seafile '+(hint.seafile_version || '—')+' · OnlyOffice '+(hint.onlyoffice_version || '—');
    const blocked = sf ? Boolean(hint.error || !Array.isArray(hint.missing))
      : isRecovery && (!hint.library || !['14','19'].includes(hint.pg));
    if(sf) actions.append(el('div',{class:'app-update-guide'},
      el('strong',{text:blocked?'Sprawdź dane Seafile':versionLabel}),
      el('span',{text:blocked?hint.error || 'Odśwież panel po aktualizacji wtyczki.':
        (!hint.seafile_version || !hint.onlyoffice_version?'Podaj brakującą wersję w formularzu. ':
          hint.legacy?'Brak pełnego manifestu. Porównaj wersje z poprzednią instalacją. ':'')+
        (hint.missing.length?'Wczytaj poprzedni .env lub uzupełnij pola '+hint.missing.join(', ')+'.':'Znaleziono zapisane hasła i klucze.')})));
    if(app.app==='immich') actions.append(el('div',{class:'app-update-guide'},
      el('strong',{text:isRecovery?'Odzyskiwanie • PostgreSQL '+(app.setup?.pg || 'nieznany'):'Start od zera'}),
      el('span',{text:blocked?'Sprawdź bibliotekę i kompletny katalog PostgreSQL 14 lub 19. Nie twórz nowej bazy w miejscu istniejącej.':
        'Wypełnij formularz. Panel utworzy katalogi i oba pliki konfiguracyjne. Nie musisz dostarczać .env ani Compose.'})));
    actions.append(
      el('button', {
        type: 'button',
        class: 'btn btn-primary btn-sm',
        disabled: !app.storage_ok || blocked,
        text: isRecovery ? 'Odzyskaj istniejącą instalację' : `Zainstaluj ${app.display_name}`,
        onClick: async () => {
          if (app.app === 'immich') return setupImmich(app,hwaccelInfo,ctx,isRecovery);
          const ports = {required:true, min:1, max:65535};
          const fields = [['port','Port aplikacji','number',{...ports, value:app.port}],
            ['autostart','Uruchamiaj po restarcie serwera','checkbox',{checked:app.autostart || !isRecovery}]];
          fields.push(['public_host','Host lub IPv4 w sieci lokalnej','text',{value:window.location.hostname.endsWith('.ts.net') ? '' : window.location.hostname}],
            ['tailscale_dns','MagicDNS (opcjonalnie)','text'],['tailscale_https_port','Port HTTPS w Tailscale','number',{...ports,value:8443}]);
          if (!isRecovery) fields.push(['admin_email','E-mail administratora Seafile','email',{required:true}],
            ['admin_password','Hasło administratora (min. 12 znaków)','password',{required:true,minlength:12}]);
          else {
            for(const [key,name,example] of [['seafile_version','Seafile','13.0.x'],['onlyoffice_version','OnlyOffice','8.1.0.1 lub 8.3.3']]) {
              const detected=hint[key];
              fields.push([key,'Wersja '+name+(detected?' (opcjonalnie)':' (wymagana)'),'text',{
                required:!detected,placeholder:detected?'Wykryto '+detected:example,
                pattern:detected?detected.replaceAll('.','[.]'):key==='seafile_version'?'13[.]0[.](0|[1-9][0-9]{0,3})':'8[.](1[.]0[.]1|3[.]3)',
                title:detected?'Zostaw puste lub wpisz '+detected:'Sprawdź wersję w poprzednim Compose. '+example}]);
            }
            for (const [name,label] of Object.entries(secretFields)) {
              const required=hint.missing.includes(name);
              fields.push([name,label,'password',{required,placeholder:required?name:'Zachowaj zapisane dane'}]);
            }
          }
          const title = (isRecovery ? 'Odzyskiwanie ' : 'Instalacja ') + app.display_name;
          const payload = await askFields(title, 'Dane w ' + app.data_path + '. Panel automatycznie pobierze brakujący Docker Engine i Compose ze stabilnego repozytorium. ' +
            (isRecovery ? versionLabel+'. Wykryte wersje zostaw puste. Podaj tylko brakujące numery ze starej instalacji, hasła baz i klucze JWT.' :
            'OnlyOffice i Seafile otrzymają wspólny, automatycznie wygenerowany klucz JWT.'),
            fields, isRecovery ? 'Dalej' : 'Zainstaluj',false,sf?controls=>importSeafileEnv(controls,app):null);
          if (!payload) return;
          payload.recovery_mode = isRecovery;
          payload.storage_uuid = app.storage_uuid;
          payload.data_path = app.data_path;
          if (app.app === 'seafile' && isRecovery) {
            const seafile_version=payload.seafile_version || hint.seafile_version;
            const onlyoffice_version=payload.onlyoffice_version || hint.onlyoffice_version;
            delete payload.seafile_version;
            delete payload.onlyoffice_version;
            const ok=await confirmDialog({title:'Odzyskać Seafile '+seafile_version+' i OnlyOffice '+onlyoffice_version+'?',message:'Dane w '+app.data_path+' · port '+payload.port,
              details:'Potwierdź zgodność wersji ze starą instalacją i kopię biblioteki oraz obu baz. Uruchomienie może zmienić bazy i konfigurację.',
              confirmText:'Mam kopię, odzyskaj',danger:true});
            if(!ok) return;
            payload.recovery_versions={seafile_version,onlyoffice_version};
            payload.secrets_override = {};
            for (const key of Object.keys(payload)) if (/^[A-Z_]+$/.test(key)) {
              if (payload[key]) payload.secrets_override[key] = payload[key];
              delete payload[key];
            }
          }
          await ctx.runJob(app.app, 'install', payload, `${isRecovery ? 'Odzyskiwanie' : 'Instalacja'} ${app.display_name}`);
        },
      }),
    );
  } else {
    actions.append(
      el('button', {
        type: 'button',
        class: 'btn btn-primary btn-sm',
        disabled: isRunning || !app.storage_ok,
        text: 'Uruchom',
        onClick: () => ctx.runJob('apps', 'start', { app: app.app }, `Uruchamianie ${app.display_name}`),
      }),
      el('button', {
        type: 'button',
        class: 'btn btn-secondary btn-sm',
        disabled: !isRunning,
        text: 'Zatrzymaj',
        onClick: () => ctx.runJob('apps', 'stop', { app: app.app }, `Zatrzymywanie ${app.display_name}`),
      }),
      el('button', {
        type: 'button',
        class: 'btn btn-secondary btn-sm',
        disabled: !app.storage_ok,
        text: 'Uruchom ponownie',
        onClick: () => ctx.runJob('apps', 'restart', { app: app.app }, `Restart ${app.display_name}`),
      }),
      el('button', {
        type: 'button',
        class: 'btn btn-secondary btn-sm',
        disabled: !app.storage_ok,
        text: 'Aktualizuj',
        onClick: async () => {
          const ok = await confirmDialog({
            title: `Aktualizacja ${app.display_name}`,
            message: `Zaktualizować ${app.display_name} według reguł z sekcji Aktualizacje? Najpierw sprawdź kopię danych.`,
            confirmText: 'Aktualizuj',
          });
          if (!ok) return;
          await ctx.runJob(app.app, 'update', {}, `Aktualizacja ${app.display_name}`);
        },
      }),
    );

    if (detail && app.app === 'immich') {
      actions.append(el('button', {
        type: 'button', class: 'btn btn-secondary btn-sm', text: 'Sprawdź Machine Learning',
        disabled: !app.storage_ok || !app.storage_uuid || app.runtime_state !== 'running',
        onClick: async () => {
          const ok = await confirmDialog({
            title: 'Sprawdzić połączenie z Machine Learning?',
            message: 'Panel sprawdzi port 3003 z kontenera Immich. Jeśli ML odpowiada, konfiguracja pozostanie bez zmian.',
            details: 'Jeśli ML nie odpowiada, panel zapisze kopię Compose i odtworzy tylko kontener ML. Wyszukiwanie może być chwilowo niedostępne.',
            confirmText: 'Sprawdź i w razie potrzeby napraw',
          });
          if (ok) await ctx.runJob('immich', 'repair-ml', {confirmed:true, uuid:app.storage_uuid}, 'Sprawdzanie Machine Learning');
        },
      }));
    }

    if (app.app === 'seafile') {
      actions.append(
        el('button', {
          type: 'button',
          class: 'btn btn-ghost btn-sm',
          text: 'Diagnostyka OnlyOffice',
          onClick: async () => {
            const diag = await callBackend('seafile', 'diagnose-onlyoffice');
            const summary = diag.checks.map((c) => `${c.ok ? '[OK]' : '[BŁĄD]'} ${c.label}: ${c.detail}`).join('\n');
            showLogDialog('Diagnostyka integracji Seafile ↔ OnlyOffice', summary);
          },
        }),
      );
    }

    actions.append(
      el('button', {
        type: 'button',
        class: 'btn btn-danger btn-sm',
        text: 'Inne opcje odinstalowania…',
        onClick: async () => {
          const choice = await askFields('Odinstalowanie ' + app.display_name,
            'Dane w ' + app.data_path + '. Kopie zapasowe przechowywane oddzielnie zostaną zachowane.', [
              ['mode','Co zrobić z danymi i ustawieniami?', [
                ['keep_all','Zachowaj dane i konfigurację'],
                ['keep_data','Zachowaj dane, usuń lokalną konfigurację stosu'],
                ['purge_all','Usuń konfigurację i cały katalog danych'],
              ]],
            ], 'Dalej', true);
          if (!choice) return;
          const purge = choice.mode === 'purge_all';
          const ok = await confirmDialog({
            title:'Potwierdź odinstalowanie ' + app.display_name,
            message:purge ? 'Nieodwracalnie usuniesz wszystkie pliki i bazy w ' + app.data_path :
              'Usługa zostanie zatrzymana. ' + (choice.mode === 'keep_all' ? 'Zachowasz dane i konfigurację.' : 'Usunięta zostanie również lokalna konfiguracja stosu.'),
            requireTypedValue:purge ? app.data_path : '', danger:true,
            confirmText:purge ? 'Usuń trwale dane i aplikację' : 'Odinstaluj',
          });
          if (ok) await ctx.runJob('apps','uninstall',{app:app.app, ...choice, confirm_purge:purge,
            confirm_data_path:purge ? app.data_path : ''}, 'Odinstalowanie ' + app.display_name);
        },
      }),
    );
  }

  if (!app.installed && app.has_data) {
    actions.append(el('button',{type:'button',class:'btn btn-secondary btn-sm',text:'Zmień dysk danych',
      onClick:()=>ctx.navigate('storage')}));
  }
  if (app.can_remove_files && !app.external) {
    actions.append(el('button',{type:'button',class:'btn btn-danger btn-sm',text:'Usuń tylko aplikację',
      onClick:async()=>{
        const ok=await confirmDialog({
          title:'Usunąć pliki aplikacji '+app.display_name+'?',
          message:'Zachowasz wszystkie zdjęcia, dokumenty, konta i bazy w '+app.data_path+
            ' oraz prywatną konfigurację do odzyskiwania. Przed operacją pobierz prywatny ZIP.',
          details:'Panel zatrzyma usługę, usunie jej kontenery, jednostkę systemd, lokalne pliki Compose i .env oraz nieużywane obrazy aplikacji.'+
            (app.app==='seafile'?' Usunie również własną, niezmienioną konfigurację proxy Seafile.':'')+
            ' Wolumeny i obrazy baz pozostaną. Po usunięciu obu aplikacji możesz zmienić dysk w zakładce Dyski. Aby wrócić, wybierz „Odzyskaj istniejącą instalację”.',
          confirmText:'Usuń aplikację i zachowaj dane',danger:true});
        if(ok) await ctx.runJob('apps','uninstall',{app:app.app,mode:'remove_app',confirmed:true,
          confirm_data_path:app.data_path,uuid:app.storage_uuid},'Usuwanie aplikacji '+app.display_name);
      }}));
  }

  if (app.external || (app.installed && !['not_installed_data_found', 'recovery_needed'].includes(app.install_state))) {
    actions.append(
      el('a', {
        class: 'btn btn-ghost btn-sm',
        href: `http://${window.location.hostname}:${app.port}`,
        target: '_blank',
        rel: 'noopener noreferrer',
        text: 'Otwórz ↗',
      }),
      logButton(app.log_container, app.log_container || app.display_name),
    );
  }

  if (!detail) actions.append(el('button', {type:'button', class:'btn btn-secondary btn-sm',
    text:'Szczegóły', onClick:()=>ctx.navigate(app.app)}));

  // Component containers mini-list
  const compPills = (app.containers || []).map((c) =>
    pill(`${c.compose_service || c.name}: ${c.status}${c.health && c.health !== 'none' ? ` (${c.health})` : ''}`, c.running ? 'ok' : ''),
  );

  return el('div', { class: 'card' },
    el('div', { class: 'card-head' },
      el('div', {},
        el('h3', { class: 'card-title', text: app.display_name }),
        el('p', { class: 'card-meta', text: app.external ? 'Docker Compose' : `${app.storage_mode==='system'?'Dysk systemowy':'Dane'} • ${app.data_path} • Port ${app.port}` }),
      ),
      pill(t(`appStates.${app.install_state}`, app.install_state), stateTone),
    ),
    !app.storage_ok
      ? el('div', { class: 'alert alert-danger' }, (app.storage_errors || []).join(' '))
      : null,
    el('div', { class: 'btn-row' },
      pill(`Wersja: ${app.version || '—'}`),
      pill(`Zdrowie: ${app.health}`),
      app.app === 'immich' ? pill(`VAAPI / QuickSync: ${hwaccelInfo?.available ? 'Dostępne (/dev/dri)' : 'CPU'}`) : null,
    ),
    app.external ? null : el('label', { class: 'toggle-row' },
      autostartCheck,
      el('span', { text: 'Autostart przy starcie systemu (niezależny od stanu działania)' }),
    ),
    !detail && app.cpu_summary ? el('p', { class: 'card-meta mono', text: `CPU: ${app.cpu_summary}` }) : null,
    !detail && app.ram_summary ? el('p', { class: 'card-meta mono', text: `RAM: ${app.ram_summary}` }) : null,
    !detail && compPills.length ? el('div', { class: 'btn-row' }, ...compPills) : null,
    actions,
  );
}
