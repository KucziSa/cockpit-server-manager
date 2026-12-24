/**
 * Cockpit backend bridge via cockpit.spawn(['/usr/bin/python3', cli.py, ...]).
 * Never passes passwords in argv; all payloads flow over stdin as JSON.
 */
export const CLI_PATH = '/usr/local/lib/server-manager/backend/cli.py';

export function callBackend(module, action, payload = undefined, { timeoutMs = 120000, extraArgs = [] } = {}) {
  return new Promise((resolve, reject) => {
    let proc = null;
    let settled = false;

    const finish = (err, rawStdout) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (err && !rawStdout) {
        reject(new Error(err.message || String(err)));
        return;
      }
      try {
        const parsed = JSON.parse(rawStdout || '{}');
        if (parsed.ok) {
          resolve(parsed.data);
        } else {
          const msg = parsed.error?.message || 'Nieznany błąd backendu.';
          const rem = parsed.error?.remediation ? `\nSugestia: ${parsed.error.remediation}` : '';
          const error = new Error(msg + rem);
          error.code = parsed.error?.code || 'BACKEND_ERROR';
          error.details = parsed.error?.details;
          reject(error);
        }
      } catch {
        reject(new Error(err?.message || 'Nieprawidłowa odpowiedź JSON z backendu Procesy.'));
      }
    };

    const timer = setTimeout(() => {
      finish(new Error('Przekroczono czas oczekiwania na odpowiedź serwera.'));
      try { proc?.close('terminated'); } catch { /* ignore */ }
    }, timeoutMs);

    try {
      const cockpitApi = window.cockpit;
      if (!cockpitApi?.spawn) {
        throw new Error('Brak środowiska Cockpit (cockpit.spawn). Otwórz wtyczkę przez Cockpit.');
      }
      proc = cockpitApi.spawn(['/usr/bin/python3', CLI_PATH, module, action, ...extraArgs], {
        superuser: 'require',
        err: 'message',
      });
      proc.then(
        (stdout) => finish(null, stdout),
        (err, stdout) => finish(err, stdout),
      );
      // cli.py waits for EOF even on read-only requests.
      proc.input(JSON.stringify(payload ?? {}));
    } catch (err) {
      finish(err);
    }
  });
}

export async function pollJob(jobId, onUpdate, { intervalMs = 1800, maxWaitMs = 45 * 60 * 1000 } = {}) {
  const started = Date.now();
  while (Date.now() - started < maxWaitMs) {
    const job = await callBackend('jobs', 'get', undefined, { extraArgs: [jobId] });
    if (onUpdate) onUpdate(job);
    if (job.state === 'done') return job;
    if (job.state === 'error') {
      const msg = job.error?.message || job.message || 'Zadanie zakończyło się błędem.';
      const err = new Error(msg);
      err.job = job;
      throw err;
    }
    await new Promise((r) => setTimeout(r, intervalMs));
  }
  throw new Error('Przekroczono limit oczekiwania przeglądarki. Zadanie może nadal działać w tle — sprawdź Diagnostykę.');
}
