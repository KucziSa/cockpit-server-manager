/**
 * Główny router i kontroler aplikacji Cockpit „Procesy” (16 sekcji).
 */
import { callBackend, pollJob } from '../components/api.js';
import { clear, el } from '../components/dom.js';
import { t } from '../components/i18n.js';
import { showLogDialog } from '../components/modal.js';
import { initTheme } from '../components/theme.js';
import { showToast } from '../components/toast.js';

import {renderInstallation} from './installation.js';
import { renderSSH } from './ssh.js';
import { renderApps } from './apps.js';
import { renderDashboard } from './dashboard.js';
import { renderDiagnostics } from './diagnostics.js';
import { renderDocker } from './docker.js';
import { renderOverview } from './overview.js';
import { renderSamba } from './samba.js';
import { renderStorage } from './storage.js';
import { renderPower } from './power.js';
import { renderSystem } from './system.js';
import { renderTailscale } from './tailscale.js';
import { renderUpdates } from './updates.js';
import { renderWizard } from './wizard.js';

export const SECTIONS = [
  { id: 'overview', icon: '◉', render: renderOverview },
  { id: 'installation', icon: '⇩', render: renderInstallation },
  { id: 'wizard', icon: '✦', render: renderWizard },
  { id: 'storage', icon: '▤', render: renderStorage },
  { id: 'apps', icon: '⊞', render: renderApps },
  { id: 'immich', icon: '✿', render: (root, ctx) => renderApps(root, ctx, 'immich') },
  { id: 'seafile', icon: '☁', render: (root, ctx) => renderApps(root, ctx, 'seafile') },
  { id: 'docker', icon: '⬡', render: renderDocker },
  { id: 'samba', icon: '⇄', render: renderSamba },
  { id: 'tailscale', icon: '◈', render: renderTailscale },
  { id: 'ssh', icon: '⌘', render: renderSSH },
  { id: 'dashboard', icon: '⌂', render: renderDashboard },
  { id: 'power', icon: '◷', render: renderPower },
  { id: 'system', icon: '⚙', render: renderSystem },
  { id: 'updates', icon: '↻', render: renderUpdates },
  { id: 'diagnostics', icon: '⚑', render: renderDiagnostics },
];

let currentSection = 'overview';
let lastActiveJob = null;
let viewVersion = 0;
const pendingJobs = new Set();
const consoles = new Map();

function writeConsole(job, label) {
  const id = job.job_id;
  if (!id) return;
  if (!consoles.has(id)) {
    const title = el('summary');
    const output = el('pre', {tabindex:'0'});
    const close = el('button', {class:'btn btn-secondary btn-sm', text:'Zamknij dziennik', hidden:true, onClick:()=>{
      box.remove(); consoles.delete(id);
    }});
    const box = el('details',{class:'job-console',open:true},title,output,close);
    document.getElementById('job-consoles').prepend(box);
    consoles.set(id,{title,output,close});
  }
  const {title,output,close} = consoles.get(id);
  const follows = output.scrollHeight - output.clientHeight - output.scrollTop < 32;
  const state = {done:'Gotowe',error:'Błąd',queued:'W kolejce',running:'W toku'}[job.state];
  title.textContent = (label || job.module+'.'+job.action) + ' · ' + state + ' · ' + (job.percent || 0) + '%';
  output.textContent = job.log || job.message || 'Oczekiwanie na pierwszy wpis…';
  if (follows) output.scrollTop = output.scrollHeight;
  close.hidden = !['done','error'].includes(job.state);
}

function setSidebarOpen(open) {
  const sidebar = document.getElementById('sidebar');
  const backdrop = document.getElementById('drawer-backdrop');
  const openBtn = document.getElementById('open-sidebar');
  if (!sidebar) return;
  sidebar.classList.toggle('open', open);
  if (backdrop) backdrop.hidden = !open;
  if (openBtn) openBtn.setAttribute('aria-expanded', String(open));
}

function updateJobBanner(job, label) {
  const banner = document.getElementById('active-job-banner');
  const indicator = document.getElementById('jobs-indicator');
  if (!banner) return;
  if (!job) {
    banner.hidden = true;
    if (indicator) indicator.hidden = true;
    return;
  }
  writeConsole(job, label);
  lastActiveJob = job;
  banner.hidden = false;
  if (indicator) indicator.hidden = job.state === 'done' || job.state === 'error';
  document.getElementById('job-banner-title').textContent = label || `${job.module}.${job.action}`;
  const pct = Number(job.percent || 0);
  document.getElementById('job-banner-percent').textContent = `${pct}%`;
  document.getElementById('job-banner-bar').style.width = `${pct}%`;
  document.getElementById('job-banner-msg').textContent = job.message || '';
}

async function updateSidebarGuardPill() {
  const pillEl = document.getElementById('guard-pill');
  if (!pillEl) return;
  try {
    const res = await callBackend('overview', 'summary');
    const hostEl = document.getElementById('sidebar-host');
    if (hostEl && res.system?.hostname) hostEl.textContent = res.system.hostname;
    if (res.guard?.ok) {
      pillEl.className = 'pill pill-ok';
      pillEl.textContent = res.guard.mode==="system" ? "● Dysk systemowy OK" : "● " + res.guard.mount_point + " OK";
    } else {
      pillEl.className = 'pill pill-danger';
      pillEl.textContent = `● Brak dysku danych`;
    }
  } catch {
    pillEl.className = 'pill pill-warn';
    pillEl.textContent = '● Brak dostępu root';
  }
}

async function runJob(module, action, payload, label) {
  const group = payload?.app || module;
  if (pendingJobs.has(group)) return showToast('Zadanie tej usługi jest już uruchomione.', 'warn');
  pendingJobs.add(group);
  try {
    const submitted = await callBackend(module, action, payload);
    const jobId = submitted.job_id;
    if (!jobId) {
      showToast(`${label}: zakończono.`, 'ok');
      await refresh();
      return;
    }
    showToast(`${label}: uruchomiono w tle.`, 'ok');
    updateJobBanner({ job_id: jobId, module, action, state: 'queued', percent: 5, message: 'Uruchamianie zadania…' }, label);
    const done = await pollJob(jobId, (j) => updateJobBanner(j, label), action.startsWith("migrate-") ? {maxWaitMs:86400000} : {});
    updateJobBanner(done, label);
    showToast(`${label}: zakończono pomyślnie.`, 'ok');
    setTimeout(() => { if (lastActiveJob?.job_id === jobId) updateJobBanner(null); }, 4000);
    await refresh();
  } catch (err) {
    showToast(`${label}: ${err.message}`, 'error', 8000);
    if (err.job) updateJobBanner(err.job, label);
    await refresh();
  } finally { pendingJobs.delete(group); }
}

async function navigate(sectionId) {
  const sec = SECTIONS.find((s) => s.id === sectionId) || SECTIONS[0];
  currentSection = sec.id;
  setSidebarOpen(false);

  // Update active nav item
  for (const btn of document.querySelectorAll('.nav-item')) {
    if (btn.dataset.section === sec.id) btn.setAttribute('aria-current', 'page');
    else btn.removeAttribute('aria-current');
  }

  document.getElementById('page-title').textContent = t(`sections.${sec.id}.title`, sec.id);
  document.getElementById('page-subtitle').textContent = t(`sections.${sec.id}.subtitle`, '');
  await refresh();
}

async function refresh() {
  const version = ++viewVersion;
  const root = document.getElementById('view-root');
  const sec = SECTIONS.find((s) => s.id === currentSection) || SECTIONS[0];
  clear(root);
  root.append(el('div', { class: 'card' }, el('div', { class: 'btn-row' }, el('span', { class: 'spinner' }), el('span', { text: 'Wczytywanie danych z serwera…' }))));
  try {
    const next = document.createElement('div');
    await sec.render(next, { navigate, refresh, runJob });
    if (version !== viewVersion) return;
    root.replaceChildren(...next.childNodes);
    updateSidebarGuardPill();
  } catch (err) {
    if (version !== viewVersion) return;
    clear(root);
    root.append(
      el('div', { class: 'alert alert-danger' },
        el('strong', { text: 'Nie udało się wczytać sekcji.' }),
        el('span', { text: err.message || String(err) }),
        el('div', { class: 'btn-row' },
          el('button', { type: 'button', class: 'btn btn-secondary btn-sm', text: 'Spróbuj ponownie', onClick: () => refresh() }),
        ),
      ),
    );
  }
}

function bootstrap() {
  initTheme(document.getElementById('theme-select'));

  const nav = document.getElementById('main-nav');
  for (const sec of SECTIONS) {
    nav.append(
      el('button', {
        type: 'button',
        class: 'nav-item',
        dataset: { section: sec.id },
        onClick: () => navigate(sec.id),
      },
        el('span', { class: 'nav-icon', 'aria-hidden': 'true', text: sec.icon }),
        el('span', { text: t(`sections.${sec.id}.title`, sec.id) }),
      ),
    );
  }

  document.getElementById('open-sidebar')?.addEventListener('click', () => setSidebarOpen(true));
  document.getElementById('close-sidebar')?.addEventListener('click', () => setSidebarOpen(false));
  document.getElementById('drawer-backdrop')?.addEventListener('click', () => setSidebarOpen(false));
  document.getElementById('refresh-view')?.addEventListener('click', () => refresh());
  document.getElementById('jobs-indicator')?.addEventListener('click', () => {
    const box=document.querySelector('#job-consoles details');
    if (box) { box.open=true; box.scrollIntoView({block:'center'}); }
  });
  document.getElementById('job-banner-log-btn')?.addEventListener('click', async () => {
    if (!lastActiveJob?.job_id) return;
    const full = await callBackend('jobs', 'get', undefined, { extraArgs: [lastActiveJob.job_id] });
    showLogDialog(`Dziennik zadania ${full.module}.${full.action}`, full.log || full.message);
  });

  navigate('overview');
  callBackend('jobs','list').then(({jobs})=>{
    for (const job of jobs || []) {
      if (!['running','queued'].includes(job.state) || consoles.has(job.job_id)) continue;
      pollJob(job.job_id, current=>updateJobBanner(current)).then(refresh).catch(e=>showToast(e.message,'error'));
    }
  }).catch(()=>{ /* overview reports missing administrative access */ });
}

if (typeof document !== 'undefined') {
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bootstrap);
  else bootstrap();
}
