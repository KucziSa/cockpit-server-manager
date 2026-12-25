import {el} from '../components/dom.js';

export const secretFields = {
  MYSQL_ROOT_PASSWORD:'Hasło root MariaDB',
  MYSQL_PASSWORD:'Hasło Seafile w MariaDB',
  SEAFILE_JWT:'Klucz JWT Seafile',
  ONLYOFFICE_JWT:'Klucz JWT OnlyOffice',
  ONLYOFFICE_DB_PASSWORD:'Hasło PostgreSQL OnlyOffice',
};

export function readSeafileEnv(text,root) {
  const values={};
  for (const raw of text.split(/\r?\n/)) {
    const m=raw.trim().match(/^([A-Z_]+)\s*=\s*(.*)$/);
    if(!m || (!Object.hasOwn(secretFields,m[1]) && !['DATA_ROOT','SEAFILE_IMAGE','ONLYOFFICE_IMAGE'].includes(m[1]))) continue;
    const [,key,field]=m;
    if(Object.hasOwn(values,key) || /[\0\x60]|\$\{/.test(field)) throw new Error('Niejednoznaczny plik. Wpisz wartości ręcznie.');
    let value=field;
    if(/^["']/.test(field)) {
      if(field.length<2 || !field.endsWith(field[0])) throw new Error('Sprawdź cudzysłowy w pliku.');
      value=field.slice(1,-1).replaceAll("\\'","'");
    } else if(/\s#/.test(field)) throw new Error('Usuń komentarze na końcu wierszy lub wpisz wartości ręcznie.');
    if(key==='DATA_ROOT' && value!==root) throw new Error('Plik dotyczy innego dysku. Sprawdź ścieżki.');
    values[key]=value;
  }
  delete values.DATA_ROOT;
  for(const [key,name,pattern] of [
    ['SEAFILE_IMAGE','seafile_version',/^seafileltd\/seafile-mc:(13\.0\.\d{1,4})$/],
    ['ONLYOFFICE_IMAGE','onlyoffice_version',/^onlyoffice\/documentserver:(8\.(?:1\.0\.1|3\.3))$/],
  ]) {
    const tag=values[key]?.match(pattern);
    if(tag) values[name]=tag[1];
    delete values[key];
  }
  if(!Object.values(values).some(Boolean)) throw new Error('Brak rozpoznanych pól Seafile w tym pliku.');
  return values;
}

export function importSeafileEnv(controls,app) {
  const info=el('span',{role:'status',class:'card-meta'});
  const input=el('input',{type:'file','aria-label':'Wczytaj .env Seafile',onChange:async()=>{
    const file=input.files[0];
    if(!file) return;
    try {
      if(file.size>131072) throw new Error('Plik jest za duży.');
      const values=readSeafileEnv(await file.text(),app.data_path.replace(/\/seafile$/,''));
      if(!input.isConnected) return;
      for(const key of ['seafile_version','onlyoffice_version']) {
        if(values[key] && app.setup[key] && values[key]!==app.setup[key]) throw new Error('Wersja w pliku różni się od wykrytej. Sprawdź kopię.');
      }
      for(const key of Object.keys(values)) controls[key].value=values[key];
      const missing=app.setup.missing.filter(k=>!controls[k].value);
      info.textContent=missing.length?'Uzupełnij pola '+missing.join(', '):'Wczytano dane. Sprawdź wersje przed odzyskaniem.';
    } catch(e) {info.textContent=e.message;}
    finally {input.value='';}
  }});
  return el('div',{class:'setup-notes'},el('label',{class:'field'},'Wczytaj poprzedni .env (opcjonalnie)',input),
    info,el('span',{class:'card-meta',text:'Na Macu pokaż ukryte pliki skrótem ⌘ ⇧ .  Plik jest odczytywany lokalnie. Dane konta administratora pozostają w bazie.'}));
}
