/**
 * Native <dialog> modals for confirmations, typed danger guards, and log viewing.
 */
import { clear, copyText, el } from './dom.js';
import { showToast } from './toast.js';

export function confirmDialog({
  title,
  message,
  details = '',
  confirmText = 'Potwierdź',
  cancelText = 'Anuluj',
  danger = false,
  requireTypedValue = '',
  requireTypedLabel = '',
}) {
  return new Promise((resolve) => {
    const dialog = document.getElementById('app-dialog');
    const titleEl = document.getElementById('dialog-title');
    const bodyEl = document.getElementById('dialog-body');
    const footEl = document.getElementById('dialog-foot');
    const closeBtn = document.getElementById('dialog-close');

    titleEl.textContent = title;
    clear(bodyEl);
    clear(footEl);

    bodyEl.append(el('p', { text: message }));
    if (details) {
      bodyEl.append(el('div', { class: `alert ${danger ? 'alert-danger' : 'alert-warn'}` }, details));
    }

    let confirmInput = null;
    const okBtn = el('button', {
      type: 'button',
      class: `btn ${danger ? 'btn-danger' : 'btn-primary'}`,
      text: confirmText,
      disabled: Boolean(requireTypedValue),
    });

    if (requireTypedValue) {
      confirmInput = el('input', {
        type: 'text',
        placeholder: requireTypedValue,
        autocomplete: 'off',
      });
      confirmInput.addEventListener('input', () => {
        okBtn.disabled = confirmInput.value.trim() !== requireTypedValue;
      });
      bodyEl.append(
        el('div', { class: 'field' },
          el('label', { text: requireTypedLabel || `Aby potwierdzić, wpisz dokładnie: ${requireTypedValue}` }),
          confirmInput,
        ),
      );
    }

    const cancelBtn = el('button', { type: 'button', class: 'btn btn-secondary', text: cancelText });
    footEl.append(cancelBtn, okBtn);

    const cleanup = (result) => {
      okBtn.removeEventListener('click', onOk);
      cancelBtn.removeEventListener('click', onCancel);
      closeBtn.removeEventListener('click', onCancel);
      dialog.removeEventListener('cancel', onEscape);
      if (dialog.open) dialog.close();
      resolve(result);
    };
    const onOk = () => cleanup(true);
    const onCancel = () => cleanup(false);

    okBtn.addEventListener('click', onOk);
    cancelBtn.addEventListener('click', onCancel);
    closeBtn.addEventListener('click', onCancel);
    const onEscape = (ev) => { ev.preventDefault(); onCancel(); };
    dialog.addEventListener('cancel', onEscape);

    dialog.showModal();
    if (confirmInput) confirmInput.focus();
  });
}

export function showLogDialog(title, logText) {
  const dialog = document.getElementById('log-dialog');
  document.getElementById('log-dialog-title').textContent = title;
  const content = document.getElementById('log-dialog-content');
  content.textContent = logText || 'Brak wpisów w dzienniku.';
  const close = () => { if (dialog.open) dialog.close(); };

  document.getElementById('log-dialog-close').onclick = close;
  document.getElementById('log-dialog-done').onclick = close;
  document.getElementById('log-dialog-copy').onclick = async () => {
    await copyText(content.textContent);
    showToast('Skopiowano logi do schowka.', 'ok');
  };
  dialog.showModal();
  content.scrollTop = content.scrollHeight;
}
