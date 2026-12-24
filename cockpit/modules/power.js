import {callBackend} from '../components/api.js';
import {copyText, el, pill} from '../components/dom.js';
import {confirmDialog} from '../components/modal.js';
import {showToast} from '../components/toast.js';

const days = ['Pn', 'Wt', 'Śr', 'Cz', 'Pt', 'So', 'Nd'];
const meta = text => el('p', {class:'card-meta', text});
const warning = text => el('div', {class:'alert alert-warn', text});
const button = (text, onClick) => el('button', {type:'button', class:'btn btn-secondary btn-sm', text, onClick});
const toggle = (title, checked, disabled=false) =>
  el('input', {type:'checkbox', role:'switch', class:'power-switch', 'aria-label':title, checked, disabled});

function editor(key, title, status) {
  const row = status.plan[key];
  const locked = key === 'wake' && !!status.rtc_issue && !row.enabled;
  const active = toggle(title, row.enabled, locked);
  const time = el('input', {type:'time', value:row.time, required:true, 'aria-label':title + ' o godzinie'});
  const choices = days.map((d,i)=> el('input', {type:'checkbox', checked:row.days.includes(i),
    'aria-label':title + ' • ' + d}));
  const preset = (label, max) => button(label, ()=>choices.forEach((c,i)=>{c.checked=i<max;}));
  const controls = el('fieldset',{class:'power-fields'},
    time,
    el('div',{class:'power-days'},choices.map((c,i)=>el('label',{},c,el('span',{text:days[i]})))),
    el('div',{class:'btn-row'},preset('Codziennie',7),preset('Pon. – pt.',5)));
  const sync = () => { controls.disabled = !active.checked; };
  active.addEventListener('change',sync);
  sync();
  const next = status.next[key];
  const card = el('section',{class:'power-event'},
    el('label',{class:'card-head'},el('strong',{text:title}),active),
    controls,meta(next ? 'Zapisany termin • '+next : 'Brak aktywnego terminu'));
  return {card, read() {
    const selected = choices.flatMap((c,i)=>c.checked?[i]:[]);
    if (active.checked && (!selected.length || !time.value)) throw new Error(title+' wymaga godziny i dnia tygodnia.');
    return {enabled:active.checked, days:selected.length ? selected : row.days, time:time.value || row.time};
  }};
}

function summary(title, row) {
  return title + ' — ' + (row.enabled ? row.time + ' (' + row.days.map(i=>days[i]).join(', ') + ')' : 'wyłączone');
}

function schedule(status, ctx) {
  const wake = editor('wake','Włączanie',status);
  const off = editor('off','Wyłączanie',status);
  const save = el('button',{class:'btn btn-primary',type:'button',text:'Zapisz harmonogram',onClick:async()=>{
    save.disabled=true;
    try {
      const plan={wake:wake.read(),off:off.read()};
      const danger=plan.off.enabled;
      const details=danger ? (plan.wake.enabled ?
        'Serwer zakończy pracę także przy otwartych sesjach. Sprawdź najpierw, czy sprzęt obsługuje start z wyłączenia przez RTC.' :
        'Po wyłączeniu serwer pozostanie wyłączony do ręcznego uruchomienia lub wybudzenia przez sieć.') : '';
      if (!await confirmDialog({title:'Zapisać harmonogram?', danger, details,
        message:[summary('Włączanie',plan.wake),summary('Wyłączanie',plan.off),status.zone].join(' · '),
        confirmText:'Zapisz plan'})) return;
      await callBackend('power','schedule',{plan,confirmed:true});
      showToast('Zapisano harmonogram.','ok');
      await ctx.refresh();
    } catch (e) { showToast(e.message,'error'); }
    finally { save.disabled=false; }
  }});
  const diff = Math.round((status.epoch - Date.now()/1000)/60);
  const running = status.plan.wake.enabled || status.plan.off.enabled;
  return el('section',{class:'card'},
    el('div',{class:'card-head'},el('h3',{class:'card-title',text:'Plan tygodnia'}),
      running ? (status.active ? pill('Aktywny','ok') : pill('Timer nie działa','danger')) : pill('Wyłączony')),
    meta('Czas serwera przy odczycie • '+status.now+' · '+status.zone),
    Math.abs(diff)>2 && warning('Zegar serwera i tego urządzenia różnią się o około '+Math.abs(diff)+' min. Plan używa czasu serwera.'),
    !status.synced && warning('System nie potwierdził synchronizacji czasu. Sprawdź zegar w przeglądzie Cockpita.'),
    el('div',{class:'power-events'},wake.card,off.card),
    status.rtc_issue && warning(status.rtc_issue),
    status.issue && status.issue!==status.rtc_issue && warning(status.issue),
    status.alarm && meta('Alarm zapisany w RTC • '+status.alarm),
    status.last && meta(status.last),
    meta('Plan działa po zamknięciu przeglądarki. Wtyczka pomija wyłączenie podczas swoich zadań i przez pierwsze 5 minut od startu.'),
    meta('Start wymaga zasilania i obsługi alarmu RTC z pełnego wyłączenia (S5) w BIOS/UEFI. Najpierw sprawdź start, mając dostęp do fizycznego przycisku.'),
    el('div',{class:'btn-row'},save));
}

function command(value) {
  return el('div',{class:'power-command'},el('code',{text:value}),button('Kopiuj',async()=>{
    try { await copyText(value); showToast('Skopiowano polecenie.','ok'); }
    catch { showToast('Zaznacz i skopiuj polecenie ręcznie.','error'); }
  }));
}

function ethernet(nic,status) {
  const check=toggle('Wake on LAN • '+nic.name,nic.enabled,!nic.supported);
  const current=el('span',{class:'card-meta',text:nic.supported ? (nic.enabled?'Włączone':'Wyłączone') : 'Niedostępne'});
  const note=el('div',{'aria-live':'polite'});
  check.addEventListener('change',async()=>{
    const enabled=check.checked;
    check.disabled=true;
    check.checked=nic.enabled;
    try {
      if (!await confirmDialog({title:enabled?'Włączyć Wake on LAN?':'Wyłączyć Wake on LAN?',
        message:nic.name+' · '+nic.mac,
        details:enabled?'Wtyczka ustawi wybudzanie pakietem Magic Packet i będzie przywracać ten tryb po restarcie.':
          'Wyłączysz wszystkie tryby wybudzania tej karty. Sprawdź, czy możesz uruchomić serwer w inny sposób.',
        danger:!enabled,confirmText:enabled?'Włącz':'Wyłącz'})) return;
      await callBackend('power','wol',{name:nic.name,mac:nic.mac,enabled,confirmed:true});
      nic.enabled=enabled;
      check.checked=enabled;
      current.textContent=enabled?'Włączone':'Wyłączone';
      note.replaceChildren(meta('Ustawienie zapisane na kolejne uruchomienia.'));
      showToast('Sterownik potwierdził zmianę Wake on LAN.','ok');
    } catch(e) {showToast(e.message,'error');}
    finally {check.disabled=!nic.supported;}
  });
  const send='wakeonlan -i '+nic.broadcast+' -p 9 '+nic.mac;
  note.append(meta(status.wol[nic.mac]===undefined?'Bieżący stan karty. Zmiana przełącznika zapisze ustawienie na kolejne uruchomienia.':
    'Zapisane po restarcie • '+(status.wol[nic.mac]?'włączone':'wyłączone')));
  return el('section',{class:'power-nic'},
    el('div',{class:'card-head'},el('strong',{text:nic.name}),el('label',{class:'btn-row'},current,check)),
    el('div',{class:'btn-row'},pill(nic.link?'Kabel podłączony':'Brak łącza',nic.link?'ok':'warn'),
      el('code',{text:'MAC '+nic.mac})),
    note,
    !nic.supported && status.ethtool && warning('Sterownik nie zgłasza obsługi Magic Packet lub karta używa chronionego trybu SecureOn.'),
    el('details',{class:'power-guide'},
      el('summary',{text:'Jak włączyć serwer przez Wake on LAN?'}),
      el('ol',{},
        el('li',{},'Podłącz zasilanie i kabel Ethernet. W BIOS/UEFI włącz Wake on LAN lub Power On by PCI-E. Jeśli tryb ErP odcina zasilanie karty po wyłączeniu, wyłącz go.'),
        el('li',{},'Włącz powyższy przełącznik. Przed wyłączeniem serwera zapisz adres MAC i polecenie poniżej na drugim urządzeniu.'),
        el('li',{},'Na Macu z Homebrew zainstaluj narzędzie raz.',command('brew install wakeonlan'),
          'Na innym Debianie lub Ubuntu użyj ',el('code',{text:'sudo apt install wakeonlan'}),'.'),
        el('li',{},'Wyłącz serwer normalnie. Z drugiego komputera w tej samej sieci lokalnej wyślij pakiet.',command(send)),
        el('li',{},'Na telefonie możesz użyć aplikacji Wake on LAN. Wpisz MAC ',el('code',{text:nic.mac}),
          ', adres rozgłoszeniowy ',el('code',{text:nic.broadcast}),' i port UDP 9. Wybierz Wake.'),
        el('li',{},'Poczekaj na uruchomienie Debiana i otwórz Cockpit. Poza domem użyj działającego urządzenia w domowej sieci do wysłania pakietu. Wyłączony serwer nie odbierze go przez własny Tailscale.'))));
}

export async function renderPower(root,ctx) {
  const s=await callBackend('power','status');
  root.append(schedule(s,ctx),el('section',{class:'card'},
    el('div',{class:'card-head'},el('h3',{class:'card-title',text:'Wake on LAN'}),pill('Magic Packet')),
    meta('Uruchamiaj serwer z innego urządzenia w sieci lokalnej. Ta opcja działa niezależnie od harmonogramu.'),
    !s.ethtool && warning('W terminalu Cockpita wykonaj sudo apt-get install ethtool i odśwież widok.'),
    !s.cards.length && warning('Nie wykryto fizycznej karty Ethernet.'),
    s.cards.map(n=>ethernet(n,s))));
}
