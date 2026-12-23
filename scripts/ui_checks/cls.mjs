#!/usr/bin/env node
// Load-time layout shift on the data pages (UI-G, 8 Dec), a pass of its own: each page is loaded fresh in a new
// target with nothing else done to it, and a PerformanceObserver set before the page's own scripts (an init script)
// adds up the layout-shift entries without recent input for 5 s. A page over 0.1 fails (exit 1); the PM's aim is
// 0.05 where the page allows it, printed as a note.
//
//   node scripts/ui_checks/cls.mjs [--base http://127.0.0.1:8771] [--only /insiders/,/status/] [--widths 1440,390]
//
// Every page whose HTML says <body class="data-page"> must have a line in cls-pages.json (the run fails otherwise),
// so a new data page cannot ship outside this pass.
import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, readlinkSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url)), site = join(here, '..', '..', 'site');
const args = process.argv.slice(2);
const opt = (n, d) => { const i = args.indexOf('--' + n); return i === -1 ? d : args[i + 1]; };
// an option this script does not know is refused, never ignored (PM, 17 Dec)
for (let i = 0; i < args.length; i++) {
  const n = args[i].replace(/^--/, '');
  if (args[i].startsWith('--') && ['base', 'only', 'widths'].includes(n) && i + 1 < args.length && !args[i + 1].startsWith('--')) { i++; continue; }
  console.error(`cls.mjs: unknown option or missing value: ${args[i]} (known: --base, --only, --widths, each with a value)`); process.exit(2);
}
const base = opt('base', process.env.UI_BASE || 'http://127.0.0.1:8771').replace(/\/$/, '');
const widths = opt('widths', '1440,390').split(',').map(Number);
const only = opt('only', '') ? new Set(opt('only').split(',')) : null;
const LIMIT = 0.1, AIM = 0.05, WAIT = 5000;
const conf = JSON.parse(readFileSync(join(here, 'cls-pages.json'), 'utf8'));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// every data page is listed
const files = [];
(function walk(d) { for (const f of readdirSync(d)) { const p = join(d, f); if (statSync(p).isDirectory()) walk(p); else if (f.endsWith('.html')) files.push(p); } })(site);
const listed = new Set(conf.pages.map((p) => p.file));
const unlisted = files.filter((f) => /<body class="[^"]*\bdata-page\b/.test(readFileSync(f, 'utf8'))).map((f) => relative(site, f)).filter((f) => !listed.has(f));
if (unlisted.length) { console.error('data pages with no line in cls-pages.json: ' + unlisted.join(', ')); process.exit(1); }

const CHROME = [process.env.CHROME_PATH, '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser'].find((p) => p && existsSync(p));
if (!CHROME) { console.error('No Chrome found; set CHROME_PATH.'); process.exit(2); }
const PREFIX = 'prv-cls-', profile = mkdtempSync(join(tmpdir(), PREFIX));
const proc = spawn(CHROME, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`, '--no-first-run', '--hide-scrollbars', '--force-color-profile=srgb', 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] });
process.on('exit', () => { try { proc.kill('SIGKILL'); } catch {} try { rmSync(profile, { recursive: true, force: true }); } catch {} });
// a killed run (Ctrl-C, a timeout's SIGTERM, a closed terminal) removes its Chrome and profile too: 'exit' does not
// fire on a signal; a SIGKILL cannot be caught, so the next run sweeps this prefix's leftovers older than 12 hours
for (const sig of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(sig, () => process.exit(130));
// a folder a live Chrome still holds (its SingletonLock names host-pid, and that pid answers) is never swept,
// however old: QA and the helper may keep a long session on this prefix (PM, 23 Dec)
const held = (p) => { try { const pid = +readlinkSync(join(p, 'SingletonLock')).split('-').pop(); if (!pid) return false; process.kill(pid, 0); return true; } catch (e) { return !!(e && e.code === 'EPERM'); } };
try { const now = Date.now(); for (const n of readdirSync(tmpdir())) if (n.startsWith(PREFIX) && join(tmpdir(), n) !== profile) { const p = join(tmpdir(), n); try { if (now - statSync(p).mtimeMs > 12 * 3600e3 && !held(p)) rmSync(p, { recursive: true, force: true }); } catch {} } } catch {}
const wsUrl = await new Promise((resolve, reject) => {
  let buf = ''; const t = setTimeout(() => reject(new Error('Chrome did not start')), 20000);
  proc.stderr.on('data', (d) => { buf += d; const m = buf.match(/DevTools listening on (ws:\/\/\S+)/); if (m) { clearTimeout(t); resolve(m[1]); } });
});
const ws = new WebSocket(wsUrl);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
let nextId = 1; const pending = new Map(), listeners = [];
ws.onmessage = (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.reject(new Error(m.error.message)) : p.resolve(m.result); }
  else if (m.method) for (const l of listeners) if (l.s === m.sessionId && l.m === m.method) l.fn(m.params);
};
const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
  const id = nextId++; pending.set(id, { resolve, reject });
  ws.send(JSON.stringify(sessionId ? { id, method, params, sessionId } : { id, method, params }));
  setTimeout(() => { if (pending.has(id)) { pending.delete(id); reject(new Error('timeout ' + method)); } }, 60000);
});

// set before any of the page's scripts: every shift without recent input, with what moved
const INIT = `window.__cls={v:0,e:[]};try{new PerformanceObserver(function(l){l.getEntries().forEach(function(e){if(e.hadRecentInput)return;window.__cls.v+=e.value;window.__cls.e.push({v:e.value,t:Math.round(e.startTime),s:(e.sources||[]).map(function(x){var n=x.node;return n&&n.nodeType===1?n.tagName.toLowerCase()+(n.id?'#'+n.id:'')+(typeof n.className==='string'&&n.className?'.'+n.className.trim().split(/\\s+/)[0]:''):n?n.nodeName:'?'})})})}).observe({type:'layout-shift',buffered:true})}catch(e){}`;

let failures = 0, views = 0;
for (const page of conf.pages) {
  if (only && !only.has(page.path)) continue;
  for (const width of page.widths || widths) {
    const mobile = width < 600;
    const { browserContextId } = await send('Target.createBrowserContext');
    const { targetId } = await send('Target.createTarget', { url: 'about:blank', browserContextId });
    const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true });
    for (const d of ['Page', 'Runtime']) await send(d + '.enable', {}, sessionId);
    await send('Emulation.setDeviceMetricsOverride', { width, height: mobile ? 844 : 900, deviceScaleFactor: 1, mobile }, sessionId);
    await send('Page.addScriptToEvaluateOnNewDocument', { source: INIT }, sessionId);
    await send('Page.navigate', { url: base + page.path }, sessionId);
    await sleep(WAIT);
    const r = await send('Runtime.evaluate', { expression: 'window.__cls', returnByValue: true }, sessionId).catch(() => null);
    await send('Target.closeTarget', { targetId }); await send('Target.disposeBrowserContext', { browserContextId }).catch(() => {});
    const c = (r && r.result && r.result.value) || null; views++;
    if (!c) { failures++; console.log(`FAIL ${page.path} @${width}  no measurement`); continue; }
    const over = c.v > LIMIT, top = c.e.sort((a, b) => b.v - a.v).slice(0, 3).map((e) => `${e.v.toFixed(3)} at ${e.t} ms: ${e.s.join(', ')}`);
    if (over) failures++;
    console.log(`${over ? 'FAIL' : 'ok  '} ${page.path} @${width}  CLS ${c.v.toFixed(3)}${!over && c.v > AIM ? ' (over the 0.05 aim)' : ''}${c.v > 0.01 ? '\n       ' + top.join('\n       ') : ''}`);
  }
}
console.log(`\n${views} page views, ${failures} over ${LIMIT}.`);
ws.close();
process.exit(failures ? 1 : 0);
