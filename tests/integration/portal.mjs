import assert from 'node:assert/strict';
import {mkdir} from 'node:fs/promises';
import {execFileSync} from 'node:child_process';
const {chromium}=await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assets=JSON.parse(execFileSync('python3',['-c',`
import json
from backend.nginx.manager import render_dashboard_html, DASHBOARD_CSS, DASHBOARD_JS, default_config
cfg=default_config()['dashboard']
cfg['buttons'][0]['remote_url']='https://manual.test.ts.net:8443/'
print(json.dumps({'/':render_dashboard_html(cfg), '/dashboard.css':DASHBOARD_CSS, '/dashboard.js':DASHBOARD_JS}))
`]));
const browser=await chromium.launch({executablePath:process.env.CHROME_BINARY,headless:true});
try {
  const page=await browser.newPage();
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('console',e=>{if(e.type()==='error')errors.push(e.text())});
  const services={immich:{port:2283,remote:'https://nas.test.ts.net:8445/'},seafile:{port:8080,remote:'https://nas.test.ts.net:8443/'}};
  await page.route('**/*',route=>{
    const file=new URL(route.request().url()).pathname;
    if(file==='/services.json')return route.fulfill({json:services});
    if(!(file in assets))return route.abort();
    return route.fulfill({body:assets[file],contentType:file.endsWith('css')?'text/css':file.endsWith('js')?'text/javascript':'text/html',
      headers:{'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'"}});
  });
  await mkdir('dist',{recursive:true});
  await page.goto('http://dom.local:80/');
  assert.equal(await page.locator('.card').count(),3);
  assert.equal(await page.locator('[data-card-id="cockpit"]').getAttribute('href'),'https://dom.local:9090/server-manager');
  for(const [width,height,theme] of [[1440,900,'light'],[1024,840,'gradient'],[390,844,'dark'],[320,640,'light']]){
    await page.setViewportSize({width,height});
    await page.selectOption('#theme-select',theme);
    await page.reload();
    assert.equal(await page.locator('html').getAttribute('data-theme'),theme);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0);
    const color=await page.locator('body').evaluate(node=>getComputedStyle(node).backgroundColor);
    if(theme==='light')assert.equal(color,'rgb(250, 249, 245)');
    if(theme==='dark')assert.equal(color,'rgb(16, 22, 28)');
    if(width>320)await page.screenshot({path:'dist/portal-'+theme+'.png',fullPage:true});
  }
  services.immich.port=3333;
  await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
  await page.waitForSelector('a[href="http://dom.local:3333/"]',{timeout:3000});
  await page.goto('http://100.64.10.20/');
  await page.waitForSelector('a[href="http://100.64.10.20:3333/"]',{timeout:3000});
  await page.goto('https://nas.test.ts.net/');
  await page.waitForSelector('a[href="https://nas.test.ts.net:8445/"]',{timeout:3000});
  assert.equal(await page.locator('[data-card-id="seafile"]').getAttribute('href'),'https://manual.test.ts.net:8443/');
  assert.deepEqual(errors,[]);
  console.log('PASS portal LAN, Tailscale, custom route, registry refresh, themes, 4 widths, CSP');
} finally { await browser.close(); }
