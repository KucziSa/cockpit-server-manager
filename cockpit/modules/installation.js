import {callBackend} from '../components/api.js';
import {clear, el, copyText} from '../components/dom.js';
import {confirmDialog} from '../components/modal.js';
import {showToast} from '../components/toast.js';
import {zipFiles} from '../components/zip.js';

const steps = [
  ['Przygotuj Debiana 13', 'Zainstaluj system na dysku systemowym. Możesz używać jednego dysku lub osobnego dysku danych. Skopiuj na serwer pobrany pakiet wtyczki i otwórz terminal w katalogu pobrania.',
    'sudo apt update\nsudo apt install -y cockpit python3\nsudo systemctl enable --now cockpit.socket\ntar -xzf server-manager.tar.gz\ncd plugin\nsudo bash scripts/install.sh'],
  ['Otwórz Procesy', 'Zaloguj się do Cockpita przez HTTPS na porcie 9090 i włącz dostęp administracyjny. Wybierz Konfigurator i odzyskiwanie. Sprawdź zasoby, sieć i wykryte usługi.'],
  ['Wybierz dysk danych', 'Jeśli masz jeden dysk, w zakładce Immich, Seafile lub Dyski wybierz „Użyj dysku systemowego”. Panel sprawdzi UUID i utworzy /srv/server-manager-data. Przed reinstalacją Debiana skopiuj bibliotekę, bazy i prywatną konfigurację na inny nośnik. Dla osobnego dysku porównaj model, pojemność i UUID. W Dyskach przeskanuj partycję i wybierz ją jako dysk danych. Zaznacz montowanie przy starcie. Dla dysku z danymi pomiń formatowanie. Sprawdź stan ochrony i wolne miejsce.'],
  ['Przywróć ustawienia lub zacznij od zera', 'Dla zachowanych bibliotek odczytaj manifest .server-manager. Zweryfikuj wersje aplikacji i baz, poprzednie hasła i JWT. Przy brakach zatrzymaj się i sprawdź kopie. Dla rozpoznanych projektów na pulpicie przycisk Aktualizuj korzysta z istniejących tagów Compose.'],
  ['Zainstaluj Docker i aplikacje', 'Przed Seafile otwórz Stronę startową. Jeśli brakuje nginx, kliknij „Zainstaluj nginx i stronę”. Instalacja pierwszej aplikacji pobiera automatycznie brakujący Docker Engine i Compose ze stabilnego repozytorium Docker. W zakładce Immich wybierz port, autostart i dane bazy. Na pustym dysku możesz zostawić hasło puste. Przy odzyskiwaniu wpisz poprzednie dane i wersję lub wczytaj stary .env. Po sprawdzeniu zdjęć możesz wybrać „Sprawdź przejście na v4”. Pierwsze konto załóż na stronie Immich. Przy instalacji Seafile podaj e-mail, hasło, host LAN i opcjonalnie MagicDNS. OnlyOffice używa wspólnego JWT.'],
  ['Zmień dysk po instalacji', 'Wykonaj kopię na innym nośniku i pobierz prywatny ZIP. W każdej zainstalowanej aplikacji wybierz „Usuń tylko aplikację”. Zostaną dane i bazy. W Dyskach wybierz dysk systemowy albo zamontuj osobny bez formatowania. Zmiana lokalizacji nie kopiuje bibliotek. Po powrocie do dysku z danymi wybierz odzyskiwanie, a dla Immich v3 sprawdź zdjęcia przed osobną migracją do v4.'],
  ['Sprawdź proxy i dokumenty', 'Na nowym serwerze nginx obsługuje Seafile i ścieżkę /onlyoffice/ na wspólnym porcie. Nie zastępuj istniejącego proxy bez porównania konfiguracji. Uruchom diagnostykę OnlyOffice, prześlij plik i sprawdź zapis dokumentu.', 'sudo nginx -t\nsudo bash scripts/doctor.sh'],
  ['Skonfiguruj udziały', 'Zainstaluj Sambę, dodaj użytkowników i wybierz katalog udziału. Sprawdź zapis i odczyt z drugiego komputera. Katalog eksportu konfiguracji zawiera hasła i nie powinien być udostępniany.'],
  ['Włącz dostęp zdalny', 'Zaloguj urządzenie w Tailscale, sprawdź IPv4 i MagicDNS. Dodaj osobne reguły HTTPS Serve dla aplikacji i strony startowej. Sprawdź zapis dokumentu z urządzenia w tailnecie. W SSH sprawdź aktywne sesje i porty.'],
  ['Opublikuj stronę i sprawdź kopię', 'W sekcji Strona startowa sprawdź port, podgląd i zapisz stronę. W Ustawieniach systemowych wybierz tryb startu i przycisk zasilania. W Aktualizacjach wykonaj kopię na oddzielnym dysku i zabezpiecz osobno pliki .env. Przetestuj odtworzenie na maszynie testowej.'],
];

function button(text, fn) {
  return el('button',{class:'btn btn-secondary btn-sm',type:'button',text,onClick:async event=>{
    const node=event.currentTarget;
    node.disabled=true;
    try { await fn(); } catch(error) { showToast(error.message,'error'); }
    finally { node.disabled=false; }
  }});
}
function copy(value) {
  return button('Kopiuj',async()=>{await copyText(value);showToast('Skopiowano do schowka.','ok');});
}
function download(name, blob) {
  const href=URL.createObjectURL(blob);
  el('a',{href,download:name}).click();
  setTimeout(()=>URL.revokeObjectURL(href),5000);
}

export async function renderInstallation(root, ctx) {
  clear(root);
  const storage=await callBackend('storage','location');
  const output=el('section',{class:'card',hidden:true});
  const form=el('form',{class:'card',autocomplete:'off'});
  const grid=el('div',{class:'form-grid'});
  const fields=[
    ['email','Administrator Seafile','email',''],['password','Hasło Seafile (min. 12 znaków)','password',''],
    ['public_host','Host lub IPv4 serwera w LAN','text',window.location.hostname],
    ['mount','Ścieżka danych','text',storage.mount_point || '/srv/archive'],['port','Port Seafile','number',8080],
    ['immich_port','Port Immich','number',2283],
  ];
  for (const [name,title,type,value] of fields) {
    grid.append(el('label',{class:'field'},title,el('input',{name,type,value,required:true,
      ...(type==='password'?{autocomplete:'new-password',minlength:12}:{}),
      ...(type==='number'?{min:1,max:65535}:{})})));
  }
  function invalidate(){clear(output);output.hidden=true;}
  form.addEventListener('input',invalidate);
  form.append(el('h3',{class:'card-title',text:'Eksport plików nowej instalacji'}),el('p',{class:'card-meta',text:'Do instalacji przez panel wystarczą kroki powyżej. Ten opcjonalny zestaw ma osobne, losowe hasła baz i klucze JWT. Nie używaj ich do odtwarzania istniejących baz. W pliku Samba zastąp <user> i wskaż własny katalog udziału.'}),
    grid,el('div',{class:'btn-row'},el('button',{class:'btn btn-primary',type:'submit',text:'Wygeneruj pliki'}),
      button('Wyczyść',()=>{form.reset();invalidate();})));
  form.addEventListener('submit',async event=>{
    event.preventDefault();
    invalidate();
    const values=Object.fromEntries(new FormData(form));
    for (const field of form.elements) field.disabled=true;
    try {
      const {files}=await callBackend('installation','generate',values);
      output.hidden=false;
      const user=el('input',{name:'user',type:'text',placeholder:'Login Linux'});
      const status=el('p',{role:'status'});
      output.append(el('strong',{text:'Pliki i ZIP zawierają hasła. Przechowuj je prywatnie.'}),
        el('details',{},el('summary',{text:'Gdzie trafiają pliki przy instalacji z panelu?'}),
          el('p',{text:'Panel zapisuje compose.yaml i .env w /etc/server-manager/stacks/immich i /etc/server-manager/stacks/seafile. Sam tworzy katalogi danych na zweryfikowanym dysku. Pliki ZIP służą do oddzielnej instalacji ręcznej. Nie mieszaj haseł z obu instalacji.'}),
          el('p',{text:'Pliki .conf należą do /etc/nginx/sites-available. Strona korzysta z index.html, dashboard.css, dashboard.js i services.json w /var/www/server-manager. Prywatne pliki .env i fragment ustawień Seafile trzymaj poza katalogiem WWW.'}),
          el('p',{text:'Po pierwszym uruchomieniu Seafile panel uzupełnia seafile/data/seafile/conf/seahub_settings.py o ustawienia OnlyOffice i ponownie uruchamia kontener Seafile. Nie zastępuj całego pliku samym fragmentem.'})),
        el('div',{class:'btn-row'},button('Pobierz ZIP',()=>download('prywatna-konfiguracja.zip',zipFiles(files))),
          user,button('Utwórz katalogi na pulpicie serwera',async()=>{
            const info=await callBackend('installation','desktop',{operation:'info',user:user.value.trim()});
            if(info.existing.length) {status.textContent='Istnieją już katalogi '+info.existing.join(', ')+'. Nic nie zapisano.';return;}
            if(!await confirmDialog({title:'Utwórz 5 prywatnych katalogów',message:'Miejsce zapisu '+info.desktop+'. Zapis nie uruchamia usług.',confirmText:'Utwórz'})) return;
            const result=await callBackend('installation','desktop',{operation:'write',user:info.user,desktop:info.desktop,files});
            status.textContent=result.message;
          })),status);
      for(const [name,text] of Object.entries(files)) output.append(el('details',{},el('summary',{text:name}),
        el('div',{class:'btn-row'},copy(text),button('Pobierz plik',()=>download(name.split('/').pop(),new Blob([text])))),
        el('textarea',{readonly:true,rows:12,'aria-label':name,text})));
    } catch(error){showToast(error.message,'error');}
    finally{for (const field of form.elements) field.disabled=false;}
  });
  root.append(el('section',{class:'card'},
    el('h3',{class:'card-title',text:'Instalacja bez własnych plików'}),
    el('p',{class:'card-meta',text:'Zacznij od dysku. Wybierz aplikację i podaj dane w formularzu. Panel sam przygotuje Docker, Compose, pliki .env i katalogi. Generator poniżej jest opcjonalny.'}),
    el('div',{class:'btn-row'},button('1. Wybierz dysk',()=>ctx.navigate('storage')),
      button('2. Immich',()=>ctx.navigate('immich')),button('Seafile i OnlyOffice',()=>ctx.navigate('seafile')))),
    el('section',{class:'card guide'},el('div',{class:'card-head'},
    el('h3',{class:'card-title',text:'Od Debiana do domowego serwera'}),
    el('a',{class:'btn btn-primary btn-sm',href:'server-manager.tar.gz',download:'server-manager.tar.gz',text:'Pobierz wtyczkę'})),
    ...steps.map(([title,text,code],i)=>el('details',{},el('summary',{text:(i+1)+'. '+title}),el('p',{text}),
      code ? [el('pre',{text:code}),copy(code)] : null))),form,output);
}
