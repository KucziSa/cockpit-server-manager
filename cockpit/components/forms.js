import { clear, el } from './dom.js';

// Native constraints, keyboard submission and Escape all use the same cleanup.
export function askFields(title, intro, fields, submitText, danger = false, extra = null) {
  const dialog = document.getElementById('app-dialog');
  const body = document.getElementById('dialog-body');
  const foot = document.getElementById('dialog-foot');
  const form = document.getElementById('dialog-form');
  const close = document.getElementById('dialog-close');
  clear(body);
  clear(foot);
  document.getElementById('dialog-title').textContent = title;
  body.append(el('p', {text: intro}));
  const grid = el('div', {class:'form-grid'});
  const controls = {};
  for (const [name, label, type, attrs = {}] of fields) {
    const control = Array.isArray(type)
      ? el('select', {name}, ...type.map(([value, text]) => el('option', {value, text})))
      : el('input', {name, type, autocomplete:type === 'password' ? 'new-password' : 'off', ...attrs});
    controls[name] = control;
    grid.append(el('label', {class: type === 'checkbox' ? 'toggle-row' : 'field'}, label, control));
  }
  body.append(grid);
  if (extra) body.append(extra(controls));
  const cancel = el('button', {type:'button', class:'btn btn-secondary', text:'Anuluj'});
  foot.append(cancel, el('button', {type:'submit', class: danger ? 'btn btn-danger' : 'btn btn-primary', text:submitText}));
  return new Promise(resolve => {
    const events = new AbortController();
    const opts = {signal:events.signal};
    function finish(result) {
      events.abort();
      for (const field of Object.values(controls)) if (field.type === 'password') field.value = '';
      dialog.close();
      clear(body);
      clear(foot);
      resolve(result);
    }
    for (const btn of [cancel, close]) btn.addEventListener('click', () => finish(null), opts);
    dialog.addEventListener('cancel', event => { event.preventDefault(); finish(null); }, opts);
    form.addEventListener('submit', event => {
      event.preventDefault();
      const values = {};
      for (const [key, field] of Object.entries(controls)) {
        values[key] = field.type === 'checkbox' ? field.checked : field.type === 'number' ? field.valueAsNumber :
          field.type === 'password' ? field.value : field.value.trim();
      }
      finish(values);
    }, opts);
    dialog.showModal();
  });
}
