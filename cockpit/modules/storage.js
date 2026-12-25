/**
 * Sekcja 3: Dyski i pamięć masowa (Ochrona danych, montaż po UUID, Mount Guard, SMART)
 */
import {dataDiskCard} from '../components/data-disk.js';
import { callBackend } from '../components/api.js';
import { clear, el, formatBytes, pill } from '../components/dom.js';
import { confirmDialog } from '../components/modal.js';
import { askFields } from '../components/forms.js';
import { showToast } from '../components/toast.js';

export async function renderStorage(root, ctx) {
  const data = await callBackend('storage', 'list');
  clear(root);

  const guard = data.guard;
  if(data.system_disk)root.append(dataDiskCard(data.system_disk,ctx,true));
  root.append(
    el('div', { class: `alert ${guard.ok ? 'alert-ok' : 'alert-danger'}` },
      el('strong', { text: guard.ok ? `Zweryfikowano lokalizację ${guard.mount_point}` : `Mount Guard ZABLOKOWANY: ${guard.mount_point}` }),
      el('span', {
        text: guard.ok
          ? `Urządzenie: ${guard.mount.source} • UUID: ${guard.mount.uuid} • System plików: ${guard.mount.fstype} • Wolne: ${formatBytes(guard.free_bytes)} / ${formatBytes(guard.total_bytes)}`
          : (guard.errors || []).join(' '),
      }),
    ),
  );

  if (guard.space) {
    const {limits, level, percent} = guard.space;
    root.append(el('div', {class:'card'},
      el('div',{class:'card-head'},el('h3',{class:'card-title',text:'Zajętość dysku danych'}),
        guard.total_bytes ? pill(percent+'%',level==='ok'?'ok':level==='warn'?'warn':'danger') : null),
      el('p',{class:'card-meta',text:'Ostrzeżenie od '+limits.warn+'%, stan krytyczny od '+limits.critical+'%, blokada instalacji i aktualizacji od '+limits.block+'%. Działające usługi pozostają włączone.'}),
      el('button',{type:'button',class:'btn btn-secondary btn-sm',text:'Zmień progi',onClick:async()=>{
        const values=await askFields('Progi zajętości','Wartości w procentach, w kolejności rosnącej.',
          [['warn','Ostrzeżenie'],['critical','Stan krytyczny'],['block','Blokada']].map(([key,title])=>
            [key,title,'number',{required:true,min:1,max:100,value:limits[key]}]),'Zapisz');
        if(!values)return;
        try {await callBackend('storage','space-limits',values);await ctx.refresh();}
        catch(e){showToast(e.message,'error');}
      }})));
  }
  for (const warn of data.warnings || []) {
    root.append(el('div', { class: 'alert alert-warn' }, warn));
  }

  // Physical disks summary with SMART
  const diskRows = (data.disks || []).map((d) =>
    el('tr', {},
      el('td', { class: 'mono', text: d.path }),
      el('td', { text: `${d.model || '—'} ${d.serial ? `(${d.serial})` : ''}` }),
      el('td', { text: formatBytes(d.size) }),
      el('td', { text: d.tran || d.type }),
      el('td', {}, d.is_system_disk ? pill('Dysk systemowy (chroniony)', 'warn') : pill('Dysk dodatkowy', 'ok')),
      el('td', {}, pill(d.smart?.status || 'Brak danych', d.smart?.passed === true ? 'ok' : d.smart?.passed === false ? 'danger' : '')),
    ),
  );

  root.append(
    el('div', { class: 'card' },
      el('h3', { class: 'card-title', text: 'Dyski fizyczne i stan SMART' }),
      el('div', { class: 'table-wrap' },
        el('table', {},
          el('thead', {}, el('tr', {},
            el('th', { text: 'Urządzenie' }),
            el('th', { text: 'Model / S/N' }),
            el('th', { text: 'Pojemność' }),
            el('th', { text: 'Magistrala' }),
            el('th', { text: 'Rola' }),
            el('th', { text: 'SMART' }),
          )),
          el('tbody', {}, ...(diskRows.length ? diskRows : [el('tr', {}, el('td', { colspan: 6, text: 'Brak wykrytych dysków.' }))])),
        ),
      ),
    ),
  );

  // Partitions table with non-destructive probe & mount
  const partRows = [...(data.partitions || []), ...(data.disks || []).filter(d=>d.fstype && !d.children_count)].map((p) => {
    const isMounted = Boolean(p.mountpoint);
    const actions = el('div', { class: 'btn-row' });

    if (!p.is_system_disk) {
      actions.append(
        el('button', {
          type: 'button',
          class: 'btn btn-ghost btn-sm',
          text: 'Skanuj dane (RO)',
          onClick: async () => {
            try {
              const probe = await callBackend('storage', 'probe', { device_path: p.path });
              if (!probe.inspected) {
                showToast(probe.warning || 'Nie można zeskanować partycji.', 'warn', 7000);
              } else {
                const s = probe.summary;
                showToast(
                  `Wykryto na ${p.path}: Immich=${s.immich.found ? 'TAK' : 'nie'}, Seafile=${s.seafile.found ? 'TAK' : 'nie'}, .server-manager=${s.portable_config_found ? 'TAK' : 'nie'}`,
                  'ok',
                  7000,
                );
              }
            } catch (err) {
              showToast(err.message, 'error');
            }
          },
        }),
      );

      if (p.fstype && p.uuid && !p.duplicate_uuid && p.db_compatible_fs!==false && !p.ro) {
        actions.append(el('button', {
          type:'button', class:'btn btn-primary btn-sm',
          text:isMounted ? 'Wybierz jako dysk danych' : 'Zamontuj bez formatowania',
          onClick:async () => {
            const values = await askFields('Dysk danych', p.path + ' · ' + p.fstype + ' · UUID ' + p.uuid +
              '. Zapisywany jest identyfikator partycji. Nie zmieniamy etykiety ani systemu plików.', [
              ['mount_point','Punkt montowania','text',{value:p.mountpoint || p.fstab?.target || (guard.mode==='system'?'/srv/archive':guard.mount_point),required:true,readonly:isMounted}],
              ['persist_fstab','Montuj przy starcie systemu','checkbox',{checked:!isMounted}],
              ['set_as_data_disk','Używaj jako głównego dysku danych','checkbox',{checked:true}],
            ], isMounted ? 'Zatwierdź wybór' : 'Zamontuj');
            if (!values) return;
            try {
              const before=data.system_disk;
              if(values.set_as_data_disk && before?.previous_uuid &&
                 (before.previous_uuid!==p.uuid || before.previous_path!==values.mount_point)) {
                if(!await confirmDialog({title:'Zmienić dysk danych?',
                  message:'Immich i Seafile będą korzystać z '+values.mount_point+' (UUID '+p.uuid+').',
                  details:'Dotychczasowe dane zostaną w '+before.previous_path+' na dysku '+before.previous_uuid+
                    '. Zmiana wyboru nie kopiuje plików. Jeśli nowy dysk jest pusty, zobaczysz opcję nowej instalacji.',
                  confirmText:'Zmień lokalizację danych'}))return;
              }
              await callBackend('storage','mount',{...values,device_path:p.path,expected_uuid:p.uuid});
              showToast('Sprawdzono montowanie ' + values.mount_point, 'ok');
              ctx.refresh();
            } catch (error) { showToast(error.message,'error'); }
          },
        }));
      }
      if (isMounted) {
        actions.append(
          el('button', {
            type: 'button',
            class: 'btn btn-secondary btn-sm',
            text: 'Bezpiecznie odmontuj',
            onClick: async () => {
              const ok = await confirmDialog({
                title: 'Odmontowanie dysku',
                message: `Odmontować ${p.mountpoint}? Operacja zostanie zablokowana, jeśli działają kontenery używające tego dysku.`,
                confirmText: 'Odmontuj',
              });
              if (!ok) return;
              try {
                await callBackend('storage', 'unmount', { mount_point: p.mountpoint, remove_from_fstab: false });
                showToast(`Odmontowano ${p.mountpoint}.`, 'ok');
                ctx.refresh();
              } catch (err) {
                showToast(err.message, 'error');
              }
            },
          }),
        );
      }
    } else {
      actions.append(pill('Chroniony', 'warn'));
    }

    return el('tr', {},
      el('td', { class: 'mono', text: p.path }),
      el('td', { text: p.fstype || (p.unknown_fs_warning ? 'Nieznany (może zawierać dane!)' : '—') }),
      el('td', { text: formatBytes(p.size) }),
      el('td', { class: 'mono', text: p.uuid || '—' }),
      el('td', { text: p.label || '—' }),
      el('td', { class: 'mono', text: p.mountpoint || 'Niezamontowana' }),
      el('td', {}, actions),
    );
  });

  root.append(
    el('div', { class: 'card' },
      el('h3', { class: 'card-title', text: 'Partycje i systemy plików' }),
      el('div', { class: 'table-wrap' },
        el('table', {},
          el('thead', {}, el('tr', {},
            el('th', { text: 'Partycja' }),
            el('th', { text: 'System plików' }),
            el('th', { text: 'Rozmiar' }),
            el('th', { text: 'UUID' }),
            el('th', { text: 'Etykieta' }),
            el('th', { text: 'Montowanie' }),
            el('th', { text: 'Akcje' }),
          )),
          el('tbody', {}, ...(partRows.length ? partRows : [el('tr', {}, el('td', { colspan: 7, text: 'Brak wykrytych partycji.' }))])),
        ),
      ),
    ),
  );

  // Explicit isolated disk preparation (formatting) section
  const candidateDisks = (data.disks || []).filter((d) => !d.is_system_disk);
  const devSelect = el('select', { id: 'prep-device' },
    ...candidateDisks.map((d) => el('option', { value: d.path, text: `${d.path} — ${d.model || 'Dysk'} (${formatBytes(d.size)})` })),
  );
  const fsSelect = el('select', { id: 'prep-fs' },
    el('option', { value: 'ext4', text: 'ext4 (zalecane dla baz danych)' }),
    el('option', { value: 'xfs', text: 'xfs' }),
    el('option', { value: 'btrfs', text: 'btrfs' }),
  );
  const labelInput = el('input', { type: 'text', value: 'archive', placeholder: 'archive' });

  root.append(
    el('div', { class: 'card' },
      el('div', { class: 'card-head' },
        el('h3', { class: 'card-title', text: 'Tryb przygotowania nowego (czystego) dysku — operacja destrukcyjna' }),
        pill('Wymaga podwójnego potwierdzenia', 'danger'),
      ),
      el('div', { class: 'alert alert-danger' },
        'UWAGA: Formatowanie bezpowrotnie usuwa wszystkie dane z wybranego dysku. Nigdy nie używaj tej opcji dla dysku z istniejącymi zdjęciami lub plikami Seafile! Dysk systemowy jest twardo zablokowany.',
      ),
      candidateDisks.length
        ? el('div', { class: 'form-grid' },
            el('div', { class: 'field' }, el('label', { text: 'Dysk docelowy (wyłącznie niesystemowy)' }), devSelect),
            el('div', { class: 'field' }, el('label', { text: 'System plików' }), fsSelect),
            el('div', { class: 'field' }, el('label', { text: 'Etykieta' }), labelInput),
          )
        : el('p', { class: 'card-meta', text: 'Brak dodatkowych dysków fizycznych poza dyskiem systemowym.' }),
      candidateDisks.length
        ? el('div', { class: 'btn-row' },
            el('button', {
              type: 'button',
              class: 'btn btn-danger',
              text: 'Przygotuj i sformatuj dysk…',
              onClick: async () => {
                const targetDev = devSelect.value;
                const d = candidateDisks.find((x) => x.path === targetDev);
                const ok = await confirmDialog({
                  title: 'NIEODWRACALNE FORMATOWANIE DYSKU',
                  message: `Czy na pewno chcesz utworzyć tablicę GPT i sformatować ${targetDev} (${d?.model || ''}, ${formatBytes(d?.size || 0)}) jako ${fsSelect.value}?`,
                  details: 'Wszystkie istniejące partycje i pliki na tym dysku zostaną TRWALE USUNIĘTE.',
                  confirmText: 'Sformatuj dysk',
                  danger: true,
                  requireTypedValue: targetDev,
                  requireTypedLabel: `Wpisz dokładnie ścieżkę urządzenia (${targetDev}), aby odblokować formatowanie:`,
                });
                if (!ok) return;
                try {
                  await callBackend('storage', 'prepare', {
                    device_path: targetDev,
                    filesystem: fsSelect.value,
                    label: labelInput.value.trim(),
                    create_gpt_partition: true,
                    confirm_device: targetDev,
                    acknowledge_data_loss: true,
                  });
                  showToast(`Sformatowano dysk ${targetDev}. Możesz go teraz zamontować.`, 'ok');
                  ctx.refresh();
                } catch (err) {
                  showToast(err.message, 'error');
                }
              },
            }),
          )
        : null,
    ),
  );
}
