import {callBackend} from './api.js';
import {el,formatBytes,pill} from './dom.js';
import {confirmDialog} from './modal.js';
import {showToast} from './toast.js';

export function dataDiskCard(info,ctx,inStorage=false) {
  const title=info.selected?'Dysk systemowy':'Gdzie przechowywać dane aplikacji?';
  const actions=el('div',{class:'btn-row'});
  if(!info.selected) actions.append(el('button',{
    type:'button',class:'btn btn-primary btn-sm',text:'Użyj dysku systemowego',disabled:!!info.error,
    onClick:async e=>{
      const button=e.currentTarget;
      button.disabled=true;
      try {
        const ok=await confirmDialog({
          title:'Użyć dysku systemowego?',
          message:'Immich i Seafile z OnlyOffice będą zapisywać dane w '+info.path+
            ' na '+info.source+' (UUID '+info.uuid+'). Wolne miejsce • '+formatBytes(info.free)+'.',
          details:(info.previous_uuid?'Poprzednia lokalizacja '+info.previous_path+' pozostanie bez zmian. Pliki nie zostaną przeniesione. ':'')+
            'Zdjęcia, dokumenty i bazy dzielą miejsce z Debianem. Przed reinstalacją systemu skopiuj je na inny dysk.',
          confirmText:'Potwierdź dysk systemowy'
        });
        if(!ok)return;
        await callBackend('storage','select-system',{confirmed:true,uuid:info.uuid,
          previous_uuid:info.previous_uuid,previous_path:info.previous_path});
        showToast('Wybrano dysk systemowy dla Immich i Seafile.','ok');
        await ctx.refresh();
      } catch(error){showToast(error.message,'error',9000);}
      finally {button.disabled=false;}
    }
  }));
  if(!inStorage) actions.append(el('button',{type:'button',class:'btn btn-secondary btn-sm',
    text:'Wybierz osobny dysk',onClick:()=>ctx.navigate('storage')}));
  return el('section',{class:'card'},
    el('div',{class:'card-head'},el('h3',{class:'card-title',text:title}),
      info.selected && pill('Wybrano','ok')),
    el('p',{class:'card-meta',text:'Jeden wybór dla Immich i Seafile z OnlyOffice. Bez formatowania i przenoszenia danych.'}),
    el('p',{class:'card-meta',text:info.error || 'Dysk systemowy • '+info.source+' • wolne '+formatBytes(info.free)+' • '+info.path}),
    info.last_location && el('p',{class:'card-meta',text:'Poprzednia lokalizacja • '+info.last_location.path+
      ' • UUID '+info.last_location.uuid+'. Aby wrócić do dawnych danych, wybierz ten dysk i użyj odzyskiwania.'}),
    info.selected && el('p',{class:'card-meta',text:'Pilnuj wolnego miejsca w Debianie. Kopie zapasowe przechowuj na innym dysku.'}),
    actions);
}
