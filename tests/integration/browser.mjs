import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {execFileSync} from 'node:child_process';
const {chromium}=await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const browser=await chromium.launch({executablePath:process.env.CHROME_BINARY,headless:true});
const cfg=JSON.parse(execFileSync('python3',['-c','import json;from backend.core.config import default_config;print(json.dumps(default_config()))']));
const mock=(config)=>{
  const apps=['immich','seafile'].map(app=>({...config.apps[app],app,display_name:app,storage_ok:true,install_state:'not_installed_clean',data_path:'/srv/archive/'+app}));
  const guard={ok:true,space:{limits:{warn:80,critical:90,block:95},percent:20,level:'ok'},mount_point:'/srv/archive',mount:{uuid:'fake'},free_bytes:2e10};
  const overview={system:{hostname:'nas',memory:{},cpu:{}},guard,apps,docker:{},tailscale:{ipv4:'100.64.10.2'},samba:{}};
  const jobs=new Map();
  const replies={'system/overview':{...overview.system,root_disk:{},boot_mode:{},power_button:{}},
    'power/status':{plan:{wake:{enabled:false,time:'07:00',days:[0,1,2,3,4,5,6]},off:{enabled:false,time:'23:00',days:[0,1,2,3,4,5,6]}},
      zone:'Europe/Warsaw',now:'01.01.2027 18:47:01',synced:false,ethtool:true,next:{},wol:{},
      cards:[{name:'enp1s0',enabled:true,supported:true,mac:'02:00:00:00:00:11',broadcast:'192.0.2.255',link:true}]},
    'docker/containers':{docker:{},groups:{}},'samba/status':{service:{}},'diagnostics/doctor':{summary:{}},'jobs/list':{jobs:[]},'backup/list':{backups:[]},
    'backup/updates-check':{immich:{installed:true},seafile:{installed:true},tailscale:{installed:true}},'overview/summary':overview,'apps/list':{apps},'tailscale/status':overview.tailscale,
    'ssh/status':{installed:true,service:{active:true},socket:{},settings:{port:['22']},sessions:[],listeners:[],addresses:[],config_files:[]},
    'nginx/status':{config:config.dashboard},'storage/list':{guard,disks:[],partitions:[{path:'/dev/sda1',fstype:'ext4',uuid:'test'}]},
    'installation/generate':{files:{'immich/.env':'test'}},'installation/desktop':{existing:['immich']},
    'wizard/detect':{system:overview.system,wizard:{},docker:{},storage:{guard},missing_dependencies:[]}};
  const disk={path:'/srv/server-manager-data',uuid:'system-123',source:'/dev/sda1',free:20e9,previous_uuid:'',previous_path:'/srv/archive'};
  replies['apps/list'].system_disk=disk;
  replies['storage/list'].system_disk=disk;
  window.calls=[];
  window.seafileRestore=(manual=false)=>Object.assign(apps[1],{installed:false,install_state:'not_installed_data_found',
    setup:{seafile_version:'13.0.32',onlyoffice_version:manual?'':'8.1.0.1',legacy:true,missing:['MYSQL_PASSWORD']}});
  window.immichState=(mode)=>{
    const app=apps[0];
    const restore=mode==='restore',external=mode==='external';
    Object.assign(app,{external,installed:!restore,install_state:restore?'not_installed_data_found':'running',
      runtime_state:restore?'not_installed':'running',health:'healthy',version:mode==='v4'?'v4.0.1':'v3.2.2',
      existing:external?{supported:true,channel:'v3',directory:'/test',running:true}:null,
      setup:{library:true,pg:'14',has_password:false,previous:''}});
    app.can_remove_files=mode==='v4';
    app.storage_uuid=disk.uuid;
    replies['immich/migration-plan']={mount:'/test',uuid:'test-id',version:app.version,external,target:'v4.0.1'};
    replies['apps/private-export']={files:{'immich/.env':'test'}};
  };
  window.externalStacks = () => {
    for (const app of apps) {
      Object.assign(app, {external:true, installed:true, install_state:'running', log_container:app.app+'-1',existing:{supported:true,channel:'tag',directory:'/test',running:true},
        containers:[{name:app.app+'-1',running:true,image:app.app+':1',status:'running'}]});
      Object.assign(replies['backup/updates-check'][app.app], {external:true,current:'test-version',existing:{supported:true,channel:'tag',directory:'/test',running:true},storage_ok:true});
    }
    replies['docker/logs']={logs:'Test zewnętrznego stosu'};
  };
  window.blockProject=()=>{apps[0].existing.supported=false;};
  window.cockpit={spawn(args){
    const key=args.slice(2,4).join('/');
    let send;
    const promise=new Promise(resolve=>{send=resolve;});
    promise.input=raw=>{
      window.calls.push([key,JSON.parse(raw)]);
      let data=replies[key]||{};
      if(key==='storage/select-system'){
        disk.selected=true;
        for(const a of apps)Object.assign(a,{data_path:disk.path+'/'+a.app,storage_mode:'system',storage_uuid:disk.uuid});
      }
      if (key.endsWith('/update') || key==='backup/update-all' || key==='nginx/install' || key==='immich/repair-ml') {
        const job_id=String(window.calls.length);
        data={job_id};
        jobs.set(job_id,{module:args[2],action:args[3],key,job_id,reads:0});
      }
      if(key==='jobs/get'){
        const job=jobs.get(args[4]);
        const pending=job.key==='immich/update' && !job.reads++;
        data={...job,state:pending?'running':job.key==='tailscale/update'?'error':'done',
          percent:pending?48:100,log:job.key+(pending?' pobieranie':' dziennik')};
      }
      send(JSON.stringify({ok:true,data}));
    };
    return promise;
  }};
};
try {
  const page=await browser.newPage();
  const errors=[];
  page.on('pageerror',err=>{errors.push(err.message);console.error(err.message);});
  page.on('console',msg=>{if(msg.type()==='error'){errors.push(msg.text());console.error(msg.text());}});
  const csp=JSON.parse(await readFile('cockpit/manifest.json'))['content-security-policy'];
  await page.route('**/*',async route=>{
    const file=new URL(route.request().url()).pathname;
    if(file==='/base1/cockpit.js')return route.fulfill({contentType:'text/javascript',body:'('+mock.toString()+')('+JSON.stringify(cfg)+')'});
    if(!/^\/cockpit\/[a-z0-9_./-]+$/.test(file)) return route.abort();
    await route.fulfill({path:'.'+file,contentType:file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html',headers:{'Content-Security-Policy':csp}});
  });
  page.setDefaultTimeout(4500);
  await page.goto('http://localhost/cockpit/index.html');
  await page.getByText('100.64.10.2',{exact:false}).first().waitFor();
  async function visit(id) {
    if(await page.locator('#open-sidebar').isVisible())await page.locator('#open-sidebar').click();
    await page.locator('[data-section="'+id+'"]').click();
    await page.waitForFunction(()=>!document.querySelector('#view-root .spinner'));
    assert.doesNotMatch(await page.locator('#view-root').innerText(),/Nie udało się wczytać sekcji/);
  }
  for(const width of [1440,768,375]){
    await page.setViewportSize({width,height:900});
    for(const theme of ['dark','light']){
      await page.locator('#theme-select').selectOption(theme);
      assert.equal(await page.locator('html').getAttribute('data-theme'),theme);
      for(const id of ['overview','wizard','apps','immich','seafile','storage','ssh','dashboard','tailscale','power','system','samba','diagnostics','docker','updates','installation']){
        await visit(id);
        const overflow=await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth);
        assert.equal(overflow,0,id+' '+width+' '+theme+' overflow '+overflow);
      }
    }
  }
  await page.fill('input[name=email]','test@example.org');
  await page.fill('input[name=password]','ExampleForTest12');
  await page.getByText('Wygeneruj pliki').click();
  await page.getByText('Utwórz katalogi na pulpicie serwera').click();
  await page.getByText(/Nic nie zapisano/).waitFor();
  await page.getByText('Wyczyść',{exact:true}).click();
  assert.equal(await page.locator('input[name=password]').inputValue(),'');
  await visit('seafile');
  await page.getByText('Użyj dysku systemowego',{exact:true}).click();
  await page.keyboard.press('Escape');
  assert.equal(await page.evaluate(()=>window.calls.some(([k])=>k==='storage/select-system')),false);
  await visit('immich');
  await page.getByText('Użyj dysku systemowego',{exact:true}).click();
  await page.getByText('Potwierdź dysk systemowy',{exact:true}).click();
  await page.waitForFunction(()=>window.calls.some(([k,v])=>k==='storage/select-system' && v.confirmed && v.uuid==='system-123'));
  await page.getByText(/server-manager-data\/immich/).first().waitFor();
  await visit('apps');
  await page.getByText('Zainstaluj seafile').click();
  await page.fill('[name=admin_email]','test@example.org');
  await page.fill('[name=admin_password]','ExampleForTest12');
  await page.fill('[name=port]','8181');
  await page.locator('#dialog-foot [type=submit]').click();
  await page.waitForFunction(()=>window.calls.some(([k,v])=>k==='seafile/install' && v.storage_uuid==='system-123' && v.port===8181 && v.admin_email==='test@example.org'));
  assert.equal(await page.locator('[name=admin_password]').count(),0);
  await page.evaluate(()=>window.seafileRestore(true));
  await visit('seafile');
  await page.getByText('Odzyskaj istniejącą instalację').click();
  assert.equal(await page.locator('[name=seafile_version]').evaluate(el=>el.required),false);
  assert.equal(await page.locator('[name=onlyoffice_version]').evaluate(el=>el.required),true);
  await page.fill('[name=onlyoffice_version]','8.1.0.1');
  await page.fill('[name=MYSQL_PASSWORD]','ExampleOnly123');
  await page.locator('#dialog-foot [type=submit]').click();
  await page.getByText('Odzyskać Seafile 13.0.32 i OnlyOffice 8.1.0.1?').waitFor();
  await page.keyboard.press('Escape');
  assert.equal(await page.evaluate(()=>window.calls.some(([k,v])=>k==='seafile/install' && v.recovery_mode)),false);
  await page.evaluate(()=>window.seafileRestore());
  await visit('seafile');
  await page.getByText('Seafile 13.0.32 · OnlyOffice 8.1.0.1',{exact:true}).waitFor();
  await page.getByText('Odzyskaj istniejącą instalację').click();
  assert.equal(await page.locator('[name=MYSQL_PASSWORD]').evaluate(el=>el.required),true);
  await page.locator('input[type=file]').setInputFiles({name:'.env',mimeType:'text/plain',buffer:Buffer.from('MYSQL_PASSWORD=ExampleOnly123')});
  await page.getByText(/Wczytano dane/).waitFor();
  await page.locator('#dialog-foot [type=submit]').click();
  await page.getByText('Mam kopię, odzyskaj').click();
  await page.waitForFunction(()=>window.calls.some(([k,v])=>k==='seafile/install' && v.recovery_mode &&
    v.recovery_versions.onlyoffice_version==='8.1.0.1' && v.secrets_override.MYSQL_PASSWORD==='ExampleOnly123' && !v.MYSQL_PASSWORD));
  await visit('immich');
  await page.getByText('Zainstaluj immich',{exact:true}).click();
  await page.locator('#dialog-foot [type=submit]').click();
  await page.waitForFunction(()=>window.calls.some(([k,v])=>k==='immich/install' && !v.recovery_mode && v.storage_uuid==='system-123' && v.db_password==='' && v.db_name==='immich'));
  await page.evaluate(()=>window.immichState('restore'));
  await visit('immich');
  await page.getByText('Odzyskaj istniejącą instalację').click();
  await page.getByText('Mam stary .env (opcjonalnie)').click();
  await page.locator('input[type=file]').setInputFiles({name:'.env',mimeType:'text/plain',buffer:Buffer.from('IMMICH_VERSION=v3\nDB_PASSWORD=ExampleOnly123')});
  await page.getByText(/Wczytano rozpoznane/).waitFor();
  assert.equal(await page.locator('[name=version]').inputValue(),'v3');
  await page.keyboard.press('Escape');
  await page.getByText('Odzyskaj istniejącą instalację').click();
  assert.equal(await page.locator('[name=db_password]').inputValue(),'');
  assert.equal(await page.locator('[name=version]').inputValue(),'');
  await page.fill('[name=db_password]','ExampleOnly123');
  await page.locator('#dialog-foot [type=submit]').click();
  await page.getByText('Mam kopię, odzyskaj').click();
  await page.waitForFunction(()=>window.calls.some(([k,v])=>k==='immich/install' && v.recovery_mode && v.version===''));
  for(const [mode,action,word] of [['external','migrate-v4','IMMICH V4'],['v4','migrate-pg19','POSTGRES 19']]){
    await page.evaluate(m=>window.immichState(m),mode);
    await visit('immich');
    await page.getByText(mode==='external'?'Sprawdź przejście na v4':'Sprawdź migrację bazy',{exact:true}).click();
    await page.getByText(mode==='external'?'Przejdź do Immich v4':'Aktualizuj PostgreSQL do 19',{exact:true}).click();
    assert.equal(await page.locator('#dialog-foot .btn-danger').isDisabled(),true);
    await page.fill('#dialog-body input',word);
    await page.locator('#dialog-foot .btn-danger').click();
    await page.waitForFunction(a=>window.calls.some(([k,v])=>k==='immich/'+a && v.confirmed && v.uuid==='test-id'),action);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0);
  }
  await page.getByText('Sprawdź Machine Learning',{exact:true}).click();
  await page.keyboard.press('Escape');
  assert.equal(await page.evaluate(()=>window.calls.some(([k])=>k==='immich/repair-ml')),false);
  await page.getByText('Sprawdź Machine Learning',{exact:true}).click();
  await page.getByText('Sprawdź i w razie potrzeby napraw',{exact:true}).click();
  await page.waitForFunction(()=>window.calls.some(([k,v])=>k==='immich/repair-ml' && v.confirmed && v.uuid==='system-123'));
  await page.locator('.job-console').filter({hasText:'immich/repair-ml dziennik'}).getByText('Zamknij dziennik').click();
  await page.getByText('Pobierz prywatny ZIP').click();
  await page.keyboard.press('Escape');
  assert.equal(await page.evaluate(()=>window.calls.some(([k])=>k==='apps/private-export')),false);
  await page.getByText('Pobierz prywatny ZIP').click();
  const take=page.waitForEvent('download');
  await page.getByText('Pobierz prywatnie').click();
  assert.equal((await take).suggestedFilename(),'immich-prywatna-konfiguracja.zip');
  await page.getByText('Usuń tylko aplikację',{exact:true}).click();
  await page.keyboard.press('Escape');
  assert.equal(await page.evaluate(()=>window.calls.some(([k])=>k==='apps/uninstall')),false);
  await page.getByText('Usuń tylko aplikację',{exact:true}).click();
  await page.getByText('Usuń aplikację i zachowaj dane',{exact:true}).click();
  await page.waitForFunction(()=>window.calls.some(([k,v])=>k==='apps/uninstall' && v.mode==='remove_app' && v.confirmed &&
    v.uuid==='system-123' && v.confirm_data_path==='/srv/server-manager-data/immich' && !v.confirm_purge));
  await visit('dashboard');
  await page.locator('#view-root input[type=text]').first().fill('Mój NAS');
  await page.locator('.home-preview').getByText(/Mój NAS/).waitFor();
  await page.getByText('+ Dodaj usługę',{exact:true}).click();
  await page.locator('.dashboard-items input[type=text]').first().fill('Dokumenty');
  await page.locator('.home-preview').getByText('Dokumenty',{exact:true}).waitFor();
  await page.getByText('Zainstaluj nginx i stronę').click();
  await page.getByText('Pobierz i zainstaluj').click();
  await page.getByText('nginx/install dziennik').waitFor();
  await visit('system');
  await page.getByText('Zapisz domyślny tryb').click();
  await page.waitForFunction(()=>window.calls.some(([k,v])=>k==='system/boot-set' && v.mode==='multi-user' && v.scope==='default'));
  await visit('updates');
  for(const [name,key] of [['Immich','immich/update'],['Seafile','seafile/update'],['Tailscale','tailscale/update'],['wszystkie aplikacje','backup/update-all']]){
    const button=page.getByRole('button',{name:'Aktualizuj '+name,exact:true});
    await button.click();
    if(key==='backup/update-all') await page.getByText('Aktualizuj wszystko',{exact:true}).click();
    if(key==='immich/update'){
      await page.getByText(key+' pobieranie').waitFor();
      await button.click();
    }
    const box=page.locator('.job-console').filter({hasText:key+' dziennik'});
    await box.waitFor();
    assert.match(await box.innerText(),key==='tailscale/update'?/Błąd/:/Gotowe/);
    assert.equal(await page.evaluate(k=>window.calls.filter(([id])=>id===k).length,key),1);
    await box.getByText('Zamknij dziennik').click();
  }
  await page.evaluate(()=>window.externalStacks());
  for(const [id,other] of [['immich','seafile'],['seafile','immich']]){
    await visit(id);
    assert.equal(await page.locator('#view-root .app-update-guide').count(),1);
    assert.equal(await page.locator('#view-root a[href^="/"]').count(),0);
    const update=page.getByRole('button',{name:id==='immich'?'Aktualizuj Immich':'Aktualizuj Seafile',exact:true});
    await update.click();
    await page.getByText('Pobierz i aktualizuj',{exact:true}).click();
    await page.waitForFunction(k=>window.calls.some(([key,v])=>key===k+'/update' && v.existing && v.confirmed),id);
    const dialog=page.locator('.job-console').filter({hasText:id+'/update dziennik'});
    await dialog.getByText('Zamknij dziennik').click();
    assert.equal(await page.locator('#view-root tbody td').first().innerText(),id+'-1');
    assert.doesNotMatch(await page.locator('#view-root').innerText(),new RegExp(other+'-1'));
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0);
    await page.locator('#view-root tbody button').first().click();
    await page.getByText('Test zewnętrznego stosu',{exact:true}).waitFor();
    await page.keyboard.press('Escape');
  }
  await visit('apps');
  assert.equal(await page.getByText('Logi',{exact:true}).count(),2);
  await page.getByText('Logi',{exact:true}).first().click();
  await page.waitForFunction(()=>window.calls.some(([k,v])=>k==='docker/logs' && v.name==='immich-1'));
  await page.keyboard.press('Escape');
  await visit('updates');
  assert.equal(await page.getByText('Docker Compose',{exact:true}).count(),2);
  assert.equal(await page.getByText('Aktualizuj Immich',{exact:true}).count(),1);
  await page.getByText('Aktualizuj Seafile',{exact:true}).click();
  await page.keyboard.press('Escape');
  assert.equal(await page.evaluate(()=>window.calls.filter(([k,v])=>k==='seafile/update' && v.existing).length),1);
  await page.getByText('Aktualizuj wszystkie aplikacje',{exact:true}).click();
  await page.getByText('Aktualizuj wszystko',{exact:true}).click();
  await page.waitForFunction(()=>window.calls.some(([k,v])=>k==='backup/update-all' && v.existing?.length===2));
  await page.evaluate(()=>window.blockProject());
  await visit('immich');
  assert.equal(await page.getByText('Aktualizuj Immich',{exact:true}).isDisabled(),true);
  await visit('power');
  await page.getByText('Jak włączyć serwer przez Wake on LAN?').click();
  await page.getByText('wakeonlan -i 192.0.2.255 -p 9 02:00:00:00:00:11').waitFor();
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0);
  const wol=page.getByRole('switch',{name:/Wake on LAN/});
  await wol.click();
  await page.keyboard.press('Escape');
  assert.equal(await wol.isChecked(),true);
  assert.equal(await page.evaluate(()=>window.calls.some(([k])=>k==='power/wol')),false);
  await wol.click();
  await page.locator('#dialog-foot').getByText('Wyłącz',{exact:true}).click();
  await page.waitForFunction(()=>window.calls.some(([k,v])=>k==='power/wol' && v.enabled===false && v.confirmed));
  await page.getByRole('switch',{name:'Włączanie',exact:true}).click();
  await page.locator('input[type=time]').first().fill('06:35');
  await page.getByText('Pon. – pt.').first().click();
  await page.getByRole('switch',{name:'Wyłączanie',exact:true}).click();
  await page.getByText('Zapisz harmonogram').click();
  await page.getByText('Zapisz plan',{exact:true}).click();
  await page.waitForFunction(()=>window.calls.some(([k,v])=>k==='power/schedule' && v.confirmed && v.plan.wake.days.length===5 && v.plan.wake.time==='06:35' && v.plan.off.enabled));
  assert.deepEqual(errors,[]);
  console.log('PASS Chrome: 16 sections x 3 widths x 2 themes, forms, collision, update buttons, task logs, nginx, preview, CSP');
} finally {await browser.close();}
