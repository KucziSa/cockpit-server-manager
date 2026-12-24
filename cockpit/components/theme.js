/**
 * Display theme controller (system / light / dark). Stores only UI preference.
 */
const STORAGE_KEY = 'server-manager-theme';

export function initTheme(selectEl) {
  const media = window.matchMedia('(prefers-color-scheme: light)');
  let choice = 'system';
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved && ['system', 'light', 'dark'].includes(saved)) choice = saved;
  } catch { /* ignore private browsing */ }

  const apply = () => {
    const effective = choice === 'system' ? (media.matches ? 'light' : 'dark') : choice;
    document.documentElement.dataset.theme = effective;
  };
  apply();
  media.addEventListener('change', apply);

  if (selectEl) {
    selectEl.value = choice;
    selectEl.addEventListener('change', () => {
      choice = selectEl.value;
      try { localStorage.setItem(STORAGE_KEY, choice); } catch { /* ignore */ }
      apply();
    });
  }
}
