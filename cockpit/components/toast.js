/**
 * Accessible toast notification helper.
 */
import { el } from './dom.js';

export function showToast(message, type = 'ok', durationMs = 4500) {
  const stack = document.getElementById('toast-stack');
  if (!stack) return;
  const node = el('div', { class: `toast toast-${type}`, text: message });
  stack.append(node);
  setTimeout(() => node.remove(), durationMs);
}
