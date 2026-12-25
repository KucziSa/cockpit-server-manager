import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { t, setLocale } from '../../cockpit/components/i18n.js';
import { formatBytes, formatUptime } from '../../cockpit/components/dom.js';
import { SECTIONS } from '../../cockpit/modules/app.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pluginRoot = path.resolve(__dirname, '../..');

test('all 16 navigation sections exist and have Polish translations', () => {
  assert.equal(SECTIONS.length, 16);
  const ids = SECTIONS.map((s) => s.id);
  for (const required of [
    'overview', 'installation', 'wizard', 'storage', 'apps', 'immich', 'seafile', 'docker',
    'samba', 'tailscale', 'ssh', 'dashboard', 'power', 'system', 'updates', 'diagnostics',
  ]) {
    assert.ok(ids.includes(required), `Missing section: ${required}`);
    const title = t(`sections.${required}.title`);
    assert.notEqual(title, `sections.${required}.title`);
  }
});

test('all 9 application recovery states have Polish labels', () => {
  setLocale('pl');
  for (const st of [
    'not_installed_clean', 'not_installed_data_found', 'running', 'stopped',
    'partial', 'recovery_needed', 'migration_needed', 'repair_needed', 'storage_unavailable',
  ]) {
    assert.notEqual(t(`appStates.${st}`), `appStates.${st}`);
  }
});

test('formatBytes and formatUptime handle edge cases cleanly', () => {
  assert.equal(formatBytes(0), '0 B');
  assert.equal(formatBytes(1024), '1.0 KiB');
  assert.equal(formatBytes(1024 ** 3 * 2), '2.0 GiB');
  assert.equal(formatUptime(90061), '1 d 1 godz. 1 min');
});

test('Cockpit manifest.json defines label Procesy and strict CSP', () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(pluginRoot, 'cockpit/manifest.json'), 'utf8'));
  assert.equal(manifest.tools['server-manager'].label, 'Procesy');
  assert.match(manifest['content-security-policy'], /script-src 'self'/);
  assert.doesNotMatch(manifest['content-security-policy'], /unsafe-inline/);
});

test('all 13 mandatory documentation files exist in plugin/', () => {
  const requiredDocs = [
    'AGENTS.md', 'GEMINI.md', 'README.md', 'SPECIFICATION.md',
    'ARCHITECTURE.md', 'PROJECT_STATE.md', 'TASKS.md', 'CHANGELOG.md',
    'HANDOFF.md', 'TESTING.md', 'SECURITY.md', 'DECISIONS.md', 'KNOWN_ISSUES.md',
  ];
  for (const doc of requiredDocs) {
    const p = path.join(pluginRoot, doc);
    assert.ok(fs.existsSync(p), `Missing doc: ${doc}`);
    assert.ok(fs.statSync(p).size > 50, `Doc unexpectedly empty: ${doc}`);
  }
});

import {readPrevious} from '../../cockpit/modules/immich.js';

test('optional Immich env accepts known literals and excludes other keys',()=>{
  const text="DB_USERNAME=archive\nDB_PASSWORD='Sample Test'\nIMMICH_VERSION=v3\nOTHER=ignored";
  assert.deepEqual(readPrevious(text,'/disk/immich'),{DB_USERNAME:'archive',DB_PASSWORD:'Sample Test',IMMICH_VERSION:'v3'});
  assert.throws(()=>readPrevious(text+'\nUPLOAD_LOCATION=/wrong','/disk/immich'));
  assert.throws(()=>readPrevious(text+'\nDB_PASSWORD=second','/disk/immich'));
});

import {readSeafileEnv} from '../../cockpit/modules/seafile-recovery.js';
test('Seafile recovery imports only recognised literal fields for this disk',()=>{
  assert.deepEqual(readSeafileEnv("MYSQL_PASSWORD='pass #a'\nONLYOFFICE_JWT=example\nOTHER=ignored",'/test'),
    {MYSQL_PASSWORD:'pass #a',ONLYOFFICE_JWT:'example'});
  assert.deepEqual(readSeafileEnv("SEAFILE_IMAGE=seafileltd/seafile-mc:13.0.32\nONLYOFFICE_IMAGE=onlyoffice/documentserver:8.1.0.1",'/test'),
    {seafile_version:'13.0.32',onlyoffice_version:'8.1.0.1'});
  for(const invalid of ['MYSQL_PASSWORD=${CMD}', 'MYSQL_PASSWORD=a\nMYSQL_PASSWORD=b','DATA_ROOT=/other\nSEAFILE_JWT=a','DB_PASSWORD=a']){
    assert.throws(()=>readSeafileEnv(invalid,'/test'));
  }
});
