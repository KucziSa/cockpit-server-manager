import {callBackend} from '../components/api.js';
import {el, pill} from '../components/dom.js';
import {askFields} from '../components/forms.js';
import {confirmDialog} from '../components/modal.js';
import {showToast} from '../components/toast.js';
import {zipFiles} from '../components/zip.js';

const note = text => el('p',{class:'card-meta',text});
const heading = text => el('h3',{class:'card-title',text});
function button(text, fn, primary=false) {
  return el('button',{type:'button',text,class:'btn btn-sm '+(primary?'btn-primary':'btn-secondary'),onClick:async e=>{
    const b=e.currentTarget;
    b.disabled=true;
    try { await fn(); } catch(err) { showToast(err.message,'error',9000); }
    finally { b.disabled=false; }
  }});
}

// Deliberately parse only literal, recognised Immich keys in the browser.
export function readPrevious(text, base) {
  const values={};
  for (const raw of text.split(/\r?\n/)) {
    const m=raw.trim().match(/^(IMMICH_VERSION|DB_PASSWORD|DB_USERNAME|DB_DATABASE_NAME|IMMICH_PORT|DB_DATA_LOCATION|UPLOAD_LOCATION)\s*=\s*(.*)$/);
    if (!m) continue;
    const value=m[2].trim();
    if (Object.hasOwn(values,m[1]) || /\x00|\$\{|\x60/.test(value)) throw new Error('Niejednoznaczny plik. Wpisz dane ręcznie.');
    values[m[1]]=value.replace(/^(['"])(.*)\1$/,'$2').replaceAll("\\'","'");
  }
  if ((values.DB_DATA_LOCATION && values.DB_DATA_LOCATION!==base+'/postgres') ||
      (values.UPLOAD_LOCATION && values.UPLOAD_LOCATION!==base+'/library')) {
    throw new Error('Stary plik wskazuje inne katalogi. Porównaj dysk i położenie danych.');
  }
  if (!values.IMMICH_VERSION && !values.DB_PASSWORD) throw new Error('Nie znaleziono wersji ani hasła PostgreSQL.');
  return values;
}

function previousFile(controls,base) {
  const status=el('span',{role:'status',class:'card-meta'});
  const file=el('input',{type:'file','aria-label':'Wczytaj stary plik .env',onChange:async()=>{
    try {
      const input=file.files[0];
      if (!input) return;
      if (input.size>131072) throw new Error('Plik jest za duży.');
      const values=readPrevious(await input.text(),base);
      if (!file.isConnected) return;
      for (const [key,name] of Object.entries({IMMICH_VERSION:'version',DB_PASSWORD:'db_password',
        DB_USERNAME:'db_username',DB_DATABASE_NAME:'db_name',IMMICH_PORT:'port'})) {
        if (values[key] && !(name==='version' && controls.version.value.includes('.') && !values[key].includes('.'))) {
          controls[name].value=values[key];
        }
      }
      status.textContent='Wczytano rozpoznane pola. Sprawdź wartości przed odzyskaniem.';
    } catch (e) {status.textContent=e.message;}
    finally {file.value='';}
  }});
  return el('details',{},el('summary',{text:'Mam stary .env (opcjonalnie)'}),
    note('Wybierz plik z komputera. Przeglądarka uzupełni formularz lokalnie. Na Macu pokaż ukryte pliki skrótem ⌘ ⇧ .'),file,status);
}

export async function setupImmich(app,hw,ctx,recovery) {
  const hint=app.setup || {};
  const fields=[
    ['port','Port Immich','number',{required:true,min:1,max:65535,value:hint.port || app.port || 2283}],
    ['autostart','Uruchamiaj po restarcie','checkbox',{checked:app.autostart || !recovery}],
  ];
  if (hw?.available) fields.push(['hwaccel','Akceleracja', [['auto','Automatyczna'],['none','Wyłączona']]]);
  if (recovery) fields.push(['version','Wersja Immich (opcjonalnie)','text',
    {value:'',placeholder:'Wykryj z historii bazy',pattern:'v?[234]([.][0-9]+[.][0-9]+)?'}]);
  const identifier={required:true,pattern:'[a-zA-Z_][a-zA-Z0-9_]{0,62}'};
  fields.push(['db_username','Użytkownik PostgreSQL','text',{...identifier,value:hint.username || 'postgres'}],
    ['db_name','Nazwa bazy','text',{...identifier,value:hint.database || 'immich'}],
    ['db_password',recovery?'Poprzednie hasło PostgreSQL':'Hasło PostgreSQL (opcjonalnie)','password',
      recovery ? {required:!hint.has_password,placeholder:hint.has_password?'Zachowaj zapisane hasło':'Wymagane'} :
        {minlength:12,pattern:'[A-Za-z0-9]{12,}',placeholder:'Puste = wygeneruj losowe'}]);
  const help = recovery ?
    'Zostaw wersję pustą, aby odczytać ją z historii bazy. Wpisana wersja lub kanał muszą zgadzać się z historią. Do v4 przejdziesz osobno po sprawdzeniu zdjęć. Wpisz hasło bazy, nie hasło do konta Immich.' :
    'Panel pobierze brakujący Docker i Compose, utworzy katalogi, compose.yaml oraz .env. Hasło bazy może zostać wygenerowane lub mieć min. 12 liter i cyfr. Konto administratora założysz po otwarciu Immich.';
  const payload=await askFields(recovery?'Odzyskaj Immich':'Nowa instalacja Immich',help,fields,
    recovery?'Odzyskaj':'Zainstaluj',false,controls=>el('div',{class:'setup-notes'},
      recovery && previousFile(controls,app.data_path),
      note('Zdjęcia • '+app.data_path+'/library'),
      note('Baza • '+app.data_path+'/postgres'),
      note('Po uruchomieniu pobierz prywatny ZIP z tej zakładki. Przechowuj go poza serwerem.')));
  if (!payload) return;
  if (recovery && !await confirmDialog({title:'Odtworzyć konfigurację?',message:
    'Immich '+(payload.version || '(wersja z historii bazy)')+' · PostgreSQL '+hint.pg+' · '+app.data_path,
    details:'Uruchomienie może zmienić schemat bazy. Potwierdź zgodność wersji i dostępność kopii zdjęć oraz bazy.',
    confirmText:'Mam kopię, odzyskaj',danger:true})) return;
  await ctx.runJob('immich','install',{...payload,recovery_mode:recovery,storage_uuid:app.storage_uuid,data_path:app.data_path},recovery?'Odzyskiwanie Immich':'Instalacja Immich');
}

export function recoveryCard(app,ctx) {
  const immich=app.app==='immich';
  const installed=app.installed && app.install_state!=='recovery_needed';
  const download=button('Pobierz prywatny ZIP',async()=>{
    if(!await confirmDialog({title:'Pobrać konfigurację '+app.display_name+'?',
      message:'W paczce znajdą się bieżące pliki Compose i .env wraz z jawnymi hasłami.',
      details:'ZIP jest niezaszyfrowany. Zachowaj go w bezpiecznym miejscu. Nie publikuj go ani nie wysyłaj innym.',
      confirmText:'Pobierz prywatnie'})) return;
    const {files}=await callBackend('apps','private-export',{app:app.app,confirmed:true});
    const href=URL.createObjectURL(zipFiles(files));
    el('a',{href,download:app.app+'-prywatna-konfiguracja.zip'}).click();
    setTimeout(()=>URL.revokeObjectURL(href),5000);
  });
  return el('section',{class:'card'},heading('Co zachować na wypadek awarii?'),
    el('ol',{class:'setup-steps'},
      el('li',{},immich?'E-mail i hasło konta administratora Immich. Na nowej instalacji załóż konto przy pierwszym otwarciu w zaufanej sieci.':'E-mail i hasło administratora Seafile. Zapisz je w menedżerze haseł.'),
      el('li',{},immich?'Wersję Immich, port, użytkownika i nazwę bazy oraz hasło PostgreSQL. To odrębne dane logowania.':'Wersje Seafile i OnlyOffice, hasła baz, klucze JWT oraz ustawienia adresów.'),
      el('li',{},'Prywatną konfigurację, kopię biblioteki i zrzut bazy na osobnym nośniku. Zachowaj też ukryty katalog .server-manager z dysku danych.')),
    note(installed?'Prywatny ZIP zawiera konfigurację tej instalacji. Zdjęcia, dokumenty i bazy zabezpiecz oddzielnie.':'Po zakończeniu instalacji pojawi się tu przycisk pobrania konfiguracji wraz z hasłami.'),
    el('div',{class:'btn-row'},installed && (!app.external || app.existing?.supported) && download,
      button('Kopie zapasowe',()=>ctx.navigate('updates'))));
}

export function migrationCard(app,ctx) {
  const pg=app.setup?.pg;
  const version=app.version || '';
  const is3=/^v?3([.]|$)/.test(version);
  const is4=/^v?4([.]|$)/.test(version);
  const ready=app.runtime_state==='running' && app.storage_ok && (!app.external || app.existing?.supported);
  const panel=el('section',{class:'card'},el('div',{class:'card-head'},heading('Przejście na Immich v4'),
    pill('PostgreSQL '+(pg || '—'))),
    note('Zwykła aktualizacja pozostaje w bieżącej serii. Każdy krok wymaga osobnego potwierdzenia. Przed migracją sprawdź odtwarzanie kopii na osobnej maszynie.'),
    el('a',{target:'_blank',rel:'noopener noreferrer',href:'https://immich.app/blog/v4-migration',text:'Przeczytaj opis zmian Immich v4 ↗'}));
  const result=el('div',{'aria-live':'polite',class:'setup-notes'});
  for (const action of ['migrate-v4','migrate-pg19']) {
    const db=action==='migrate-pg19';
    const done=db?pg==='19':is4;
    const title=db?'2. PostgreSQL 19 · opcjonalnie':'1. Immich v4';
    const desc=db?'Po sprawdzeniu zdjęć i wyszukiwania możesz przenieść bazę z 14 do 19. Panel zachowa katalog 14.bak.':
      'Zachowasz PostgreSQL 14. Najpierw zaktualizuj aplikację w telefonie do v3 lub v4. Po uruchomieniu sprawdź logowanie i zdjęcia.';
    const next=button(db?'Sprawdź migrację bazy':'Sprawdź przejście na v4',async()=>{
      result.replaceChildren(note('Sprawdzam dysk, wersje, katalogi i kontenery…'));
      try {
        const plan=await callBackend('immich','migration-plan',{action},{timeoutMs:300000});
        const label=db?'Aktualizuj PostgreSQL do 19':'Przejdź do Immich v4';
        const start=button(label,async()=>{
          const token=db?'POSTGRES 19':'IMMICH V4';
          const ok=await confirmDialog({title:label,message:'Potwierdź, że masz sprawdzoną kopię zdjęć i bazy. Nastąpi przerwa w działaniu.',
            details:'Po rozpoczęciu zmiany bazy nie cofaj ręcznie wersji obrazów. Nie wyłączaj serwera.',
            confirmText:label,requireTypedValue:token,danger:true});
          if(!ok)return;
          result.replaceChildren();
          await ctx.runJob('immich',action,{uuid:plan.uuid,version:plan.version,external:plan.external,confirmed:true},label);
        },true);
        result.replaceChildren(el('div',{class:'alert alert-warn'},
          el('strong',{text:db?'PostgreSQL 14 → 19':'Immich '+plan.version+' → '+plan.target+' · PostgreSQL 14'}),
          el('span',{text:'Dysk '+plan.mount+' · UUID '+plan.uuid}),
          el('span',{text:'Przed zmianą panel zapisze konfigurację i zrzut SQL w '+plan.backup+'. Zdjęcia skopiuj osobno. Zabezpiecz kopię na innym dysku. Po migracji sprawdź też dostęp przez proxy i wyszukiwanie. Modele mogą pobierać się ponownie.'}),
          plan.external && el('span',{text:'Panel przejmie projekt z pulpitu i zachowa autostart przez systemd. Stare pliki zostaną na miejscu. Nie uruchamiaj już drugiego Compose z pulpitu.'})),
          el('div',{class:'btn-row'},start));
      } catch(e) {result.replaceChildren(el('div',{class:'alert alert-danger',text:e.message}));}
    });
    next.disabled=!ready || pg!=='14' || (db?(!is4 || app.external):!is3);
    panel.append(el('div',{class:'setup-stage'},el('div',{},el('strong',{text:title}),note(desc)),done?pill('Gotowe','ok'):next));
  }
  if (is3 && pg!=='14' || is4 && app.external && pg==='14') {
    panel.append(note('Automatyczne przejście obejmuje Immich v3 z PostgreSQL 14. Zmiana samej bazy wymaga zarządzanego projektu v4.'));
  } else if (!ready || !['14','19'].includes(pg) || (!is3 && !is4)) {
    panel.append(note('Kontrola wymaga uruchomionego, rozpoznanego projektu i zweryfikowanego dysku. W razie braków sprawdź diagnostykę.'));
  }
  panel.append(result);
  return panel;
}
