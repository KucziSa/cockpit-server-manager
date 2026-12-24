import {callBackend} from '../components/api.js';
import {clear, el, pill, copyText} from '../components/dom.js';
import {showToast} from '../components/toast.js';
import {askFields} from '../components/forms.js';
import {confirmDialog, showLogDialog} from '../components/modal.js';

export async function renderSSH(root, ctx) {
  const state = await callBackend('ssh','status');
  clear(root);
  const pending = state.pending;
  const action = (label, run, disabled = false, primary = false) => {
    const button = el('button', {type:'button', class: 'btn btn-sm ' + (primary ? 'btn-primary' : 'btn-secondary'), text:label, disabled});
    button.addEventListener('click', async () => {
      button.disabled = true;
      try { await run(); } catch (error) { showToast(error.message,'error'); }
      finally { button.disabled = disabled; }
    });
    return button;
  };
  async function change(name, data = {}) {
    const response = await callBackend('ssh', name, data);
    showToast(response.restored ? 'Przywrócono poprzednie porty SSH.' : 'Sprawdzono stan SSH.', 'ok');
    await ctx.refresh();
  }
  const commands = el('div', {class:'btn-row'});
  root.append(el('section', {class:'card'},
    el('div',{class:'card-head'},el('h3',{class:'card-title',text:'OpenSSH Server'}),
      pill(!state.installed ? 'Brak pakietu' : state.running ? 'Działa' : 'Zatrzymany', state.running ? 'ok' : 'warn')),
    el('p',{class:'card-meta',text:'Wersja ' + (state.version || '—') + ' · W repozytorium ' + (state.candidate || '—')}),
    commands));
  const pkg = state.installed ? 'update' : 'install';
  commands.append(action(state.installed ? 'Aktualizuj' : 'Zainstaluj',async () => {
    if (await confirmDialog({title:'OpenSSH Server',message:'Kontynuować instalację pakietu z repozytoriów Debiana? Usługa może zostać uruchomiona lub przeładowana.'})) {
      await ctx.runJob('ssh',pkg,{},'Pakiet OpenSSH Server');
    }
  }, Boolean(pending),!state.installed));
  if (!state.installed) return;
  if (state.config_error) root.append(el('div',{class:'alert alert-danger',text:state.config_error}));
  const socket = state.socket.active || state.socket.enabled;
  const ports = state.settings.port || [];
  const sessions = state.sessions || [];
  if (pending) {
    root.append(el('section',{class:'card'},
      el('h3',{class:'card-title',text:'Sprawdź nowe połączenie na porcie ' + pending.port}),
      el('p',{text:'Otwórz osobną sesję SSH. Bez potwierdzenia serwer wycofa zmianę o ' + new Date(pending.expires*1000).toLocaleTimeString() + '. Zachowaj bieżącą sesję.'}),
      el('div',{class:'btn-row'},
        action('Udało mi się zalogować',()=>change('confirm',{id:pending.id,login_tested:true}),false,true),
        action('Wycofaj zmianę',()=>change('rollback',{id:pending.id})))));
  }
  for (const [name, label] of [[state.running?'stop':'start',state.running?'Zatrzymaj':'Uruchom'],
    ['restart','Uruchom ponownie'],['reload','Przeładuj konfigurację'],
    [state.autostart?'disable':'enable',state.autostart?'Wyłącz autostart':'Włącz autostart']]) {
    commands.append(action(label,async () => {
      if (['stop','restart','disable'].includes(name) && !await confirmDialog({title:label+' SSH',
        message:'Potwierdź, że masz dostęp administracyjny przez Cockpit lub konsolę po zmianie dostępności SSH.',
        danger:true,confirmText:'Mam inny dostęp'})) return;
      await change(name,{confirmed:true});
    },Boolean(pending) || (name==='reload' && !state.service.active) || (name==='restart' && !state.running)));
  }
  commands.append(action('Pokaż logi',async () => showLogDialog('Dziennik SSH',(await callBackend('ssh','logs')).logs)));
  const addresses = el('div',{class:'btn-row'});
  for (const addr of state.addresses) for (const port of ports) {
    const cmd = 'ssh -p ' + port + ' użytkownik@' + addr.ip;
    addresses.append(action(addr.interface+' · '+addr.ip+' · '+port, async () => {
      await copyText(cmd); showToast('Skopiowano polecenie SSH. Zastąp „użytkownik” swoim loginem.','ok');
    }));
  }
  root.append(el('section',{class:'card'},
    el('h3',{class:'card-title',text:'Połączenia i porty'}),
    el('div',{class:'btn-row'}, pill('Autostart ' + (state.autostart?'włączony':'wyłączony')),
      pill('ssh.service ' + (state.service.active?'aktywna':'nieaktywna')),
      pill('ssh.socket ' + (state.socket.active?'aktywne':'nieaktywne'))),
    el('p',{class:'card-meta',text:'Wybierz adres, aby skopiować polecenie. Dostępność zależy od nasłuchu i zapory sieciowej.'}),addresses,
    el('div',{class:'btn-row'},
      action('Nasłuch',()=>showLogDialog('Nasłuch SSH',state.listeners.join('\n') || 'Brak wykrytego nasłuchu sshd.')),
      action('Połączenia (' + sessions.length + ')',()=>showLogDialog('Połączenia TCP SSH',sessions.join('\n') || 'Nie wykryto aktywnych połączeń.')),
      action('Dodaj port na próbę',async () => {
        const answer = await askFields('Dodatkowy port SSH','Bieżące porty zostaną zachowane. Nowy port może być dostępny na wszystkich interfejsach objętych konfiguracją SSH. Masz 3 minuty na test logowania.',
          [['port','Dodatkowy port','number',{min:1,max:65535,required:true}]],'Dodaj na 3 minuty');
        if (answer) await change('add-port',answer);
      }, Boolean(pending || socket || !state.service.active || state.config_error))),
    socket ? el('p',{class:'card-meta',text:'Przy aktywacji przez ssh.socket portami zarządza systemd. Sprawdź ustawienia gniazda przed zmianą portów.'}) : null),
    el('section',{class:'card'},el('h3',{class:'card-title',text:'Konfiguracja efektywna sshd'}),
      ...Object.entries(state.settings).map(([name,values]) => el('div',{class:'mono',text:name+' · '+values.join(', ')})),
      el('p',{class:'card-meta',text:state.config_files.join(' · ')})));
}
