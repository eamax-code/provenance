#!/usr/bin/env node
// Browser checks for the site's pages: accessibility basics, CSP, overflow and forbidden source links.
//
//   node scripts/ui_checks/check.mjs [--base http://127.0.0.1:8771] [--only /,/chat/] [--widths 1440,390]
//                                    [--out DIR] [--json]
//
// Drives an installed Chrome headless over the DevTools protocol (Node 22+, no npm install).
// Each page in pages.json is opened at every width, and in every reader theme it lists. Exit code 1
// when any FAIL is found. WARNs are printed but do not fail the run. Screenshots go to --out if given.
//
// FAIL: page errors or CSP violations, wrong HTTP status, no <main> or more than one, no skip link to
// it, no or several h1, missing html lang, images without alt, controls or links without an accessible
// name, duplicate ids, a stray "null", "undefined" or "NaN" printed as text, text under WCAG AA contrast, horizontal page overflow, forbidden source URLs or
// fields in the page (data.sec.gov, efts, GLEIF API, FIRDS files, first_detected_at, source_updated_at),
// a figure link without a visible underline (every number is a door, on every theme), a figure or data mark
// (chart label, SVG shape, HTML bar, Chart.js dataset) drawn in the brand's marker
// yellow (it may only sit behind a figure as the highlight), chart series too alike to tell apart (normal or
// colour-blind vision) or under 3:1 against the chart, a link to /docs/flags/#x with no such entry on that page, and, for an entry with sweepAt, light text under
// the marker while the provenance highlight sweeps (pixels read from a PNG of the figure at that moment).
// Also FAIL: a market named as covered that has no live source (Canadian listings, the TMX or CSE lists; two legal
// sentences exempt by name), and an in-site link whose page fails or whose #anchor is not on that page.
// And a mapping version other than /v1/stats' (the changelog: no entry for it), and a CSS custom property read with no
// fallback that nothing on the page defines.
// A page's documented API errors (a 403 demo scope, a 404 not read) are excused only by allowHttp [{status, url, code}]:
// the failed request's status, URL and JSON error.code must all match; every other failed request fails.
// FAIL also: a role="tablist" holding anything but role="tab" (no aria-pressed buttons, no Copy inside).
// FAIL also (P2-12): touch targets under 24px that sit within 24px of another, text under 12px.
// WARN: skipped heading levels.
// FAIL also (3D graph, 23 Dec): any view that requests two copies of three.js (two /vendor/three/<version>/ folders).
// Per page: selfOnly (no request to another origin), reqMust / reqNot (request URLs that must / must not appear, as
// regexes), gzBudget {match, max} (every same-origin file the view requested whose path matches, gzipped at level 9 as
// test_page_budgets.py does, summed; over max fails, and the list is printed), dpr (the device pixel ratio emulated) and
// cpuThrottle (Chrome's CPU slowdown factor, for a phone that cannot keep up). cut: the page's HTML served only up to
// the end of that text, as a slow network delivers it part way; only the view's own expectations are checked.
import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync, readdirSync, statSync, readlinkSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { gzipSync, inflateSync } from 'node:zlib';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const opt = (name, def) => { const i = args.indexOf('--' + name); return i === -1 ? def : args[i + 1]; };
const flag = (name) => args.includes('--' + name);
// an option this script does not know is refused, never ignored (PM, 17 Dec: an older checkout without --rpm, or a
// typo such as --rmp, ran a production audit unpaced without a word)
{ const VALUED = ['base', 'only', 'widths', 'out', 'rpm'], FLAGS = ['json'];
  for (let i = 0; i < args.length; i++) {
    const a = args[i], n = a.replace(/^--/, '');
    if (VALUED.includes(n) && a.startsWith('--')) { if (i + 1 >= args.length || args[i + 1].startsWith('--')) { console.error(`check.mjs: ${a} needs a value`); process.exit(2); } i++; continue; }
    if (FLAGS.includes(n) && a.startsWith('--')) continue;
    console.error(`check.mjs: unknown option ${a} (known: ${VALUED.map((v) => '--' + v).concat(FLAGS.map((f) => '--' + f)).join(', ')})`); process.exit(2);
  } }
const config = JSON.parse(readFileSync(join(here, 'pages.json'), 'utf8'));
const base = (opt('base', process.env.UI_BASE || 'http://127.0.0.1:8771')).replace(/\/$/, '');
const widths = opt('widths', '') ? opt('widths').split(',').map(Number) : config.widths;
const only = opt('only', '') ? new Set(opt('only').split(',')) : null;
const out = opt('out', '');
// --rpm "public=50,stats=100,demo=15": pace the views so the API requests the pages send stay inside a server's own
// per-address limits (production: public 60/min, stats 120/min, the demo key 60/min and 1,500/day as config.py has them (QA F-004); PM, 15 Dec: the
// pre-DNS audit runs against production's own limits). Before each view, wait while a class's requests in the last
// 60 s plus the most it has needed in one view so far would pass its budget. Off by default.
const RPM = Object.fromEntries((opt('rpm', '') || '').split(',').filter(Boolean).map((kv) => kv.split('=')).map(([k, v]) => [k.trim(), +v]));
for (const [k, v] of Object.entries(RPM)) if (!['public', 'stats', 'demo', 'keyed', 'other'].includes(k) || !(v > 0)) { console.error(`check.mjs: --rpm ${k}=${v}: classes are public, stats, demo, keyed and other, each a number above 0`); process.exit(2); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const CHROME = [
  process.env.CHROME_PATH,
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/Applications/Chromium.app/Contents/MacOS/Chromium',
  '/usr/bin/google-chrome', '/usr/bin/google-chrome-stable', '/usr/bin/chromium', '/usr/bin/chromium-browser',
].find((p) => p && existsSync(p));
if (!CHROME) { console.error('No Chrome found; set CHROME_PATH.'); process.exit(2); }
if (typeof WebSocket === 'undefined') { console.error('Node 22+ is required.'); process.exit(2); }

// ---- a tiny CDP client ----
const PREFIX = 'prv-ui-', profile = mkdtempSync(join(tmpdir(), PREFIX));
const proc = spawn(CHROME, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`,
  '--no-first-run', '--no-default-browser-check', '--hide-scrollbars', '--force-color-profile=srgb', 'about:blank'],
  { stdio: ['ignore', 'ignore', 'pipe'] });
const cleanup = () => { try { proc.kill('SIGKILL'); } catch {} try { rmSync(profile, { recursive: true, force: true }); } catch {} };
process.on('exit', cleanup);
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
let nextId = 1; const pending = new Map(); const listeners = [];
ws.onmessage = (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) { const p = pending.get(msg.id); pending.delete(msg.id); msg.error ? p.reject(new Error(msg.error.message)) : p.resolve(msg.result); }
  else if (msg.method) for (const l of listeners) if (l.session === msg.sessionId && l.method === msg.method) l.fn(msg.params);
};
const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
  const id = nextId++; pending.set(id, { resolve, reject });
  ws.send(JSON.stringify(sessionId ? { id, method, params, sessionId } : { id, method, params }));
  setTimeout(() => { if (pending.has(id)) { pending.delete(id); reject(new Error('timeout ' + method)); } }, 30000);
});

// ---- the in-page audit (runs in the browser) ----
function audit() {
  const fail = [], warn = [];
  // a closed <details> hides its body by content-visibility, and a scrolling box clips what is scrolled out of it;
  // both still give boxes, but what is in them is not seen there
  const clipped = (el, r) => { for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) { const c = getComputedStyle(a); if (c.overflowX === 'visible' && c.overflowY === 'visible') continue; const q = a.getBoundingClientRect(); if (r.bottom <= q.top || r.top >= q.bottom || r.right <= q.left || r.left >= q.right) return true; } return false; };
  const vis = (el) => { if (el.closest('details:not([open]) > :not(summary)')) return false; const s = getComputedStyle(el); const r = el.getBoundingClientRect(); return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0 && !clipped(el, r); };
  const name = (el) => (el.getAttribute('aria-label') || (el.getAttribute('aria-labelledby') || '').split(' ').map((id) => document.getElementById(id)?.textContent || '').join(' ') || el.textContent || el.getAttribute('title') || el.querySelector('img[alt]')?.alt || el.value || '').trim();
  const desc = (el) => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : '');

  if (!document.documentElement.lang) fail.push('html has no lang');
  // P2-11: a tablist holds tabs only (role="tab", chosen with aria-selected); pressed buttons and other controls belong
  // in a role="group" toolbar
  document.querySelectorAll('[role="tablist"]').forEach((tl) => {
    const bad = [...tl.querySelectorAll('button, a, [role]')].filter((c) => c.getAttribute('role') !== 'tab' || c.hasAttribute('aria-pressed'));
    if (bad.length) fail.push(`tablist "${tl.getAttribute('aria-label') || tl.id || tl.className}" holds ${bad.length} non-tab control(s), e.g. ${bad[0].tagName.toLowerCase()} "${(bad[0].textContent || '').trim().slice(0, 20)}"`);
  });
  const mains = document.querySelectorAll('main, [role=main]');
  if (mains.length !== 1) fail.push(`${mains.length} main landmarks (want 1)`);
  const skip = [...document.querySelectorAll('a[href^="#"]')].find((a) => /skip/i.test(a.textContent));
  if (!skip) fail.push('no skip link');
  else if (!document.getElementById(skip.getAttribute('href').slice(1))) fail.push(`skip link target ${skip.getAttribute('href')} missing`);
  const h1s = [...document.querySelectorAll('h1')].filter(vis);
  if (h1s.length !== 1) fail.push(`${h1s.length} visible h1 (want 1)`);
  // a missing field rendered as text, anywhere visible (PM, 13 Dec: "for your first undefined months")
  const junk = (document.body.innerText || '').match(/\bundefined\b|\bNaN\b|\[object Object\]/);
  if (junk) fail.push(`visible text says "${junk[0]}": a missing field rendered`);
  let last = 0;
  for (const h of [...document.querySelectorAll('h1,h2,h3,h4,h5,h6')].filter(vis)) {
    const n = +h.tagName[1]; if (last && n > last + 1) warn.push(`heading skips h${last}→h${n}: "${h.textContent.trim().slice(0, 40)}"`); last = n;
  }
  for (const img of document.querySelectorAll('img')) if (!img.hasAttribute('alt')) fail.push(`img without alt: ${img.src.slice(-50)}`);
  for (const img of document.querySelectorAll('img')) if (img.complete && img.naturalWidth === 0 && vis(img)) fail.push(`broken image: ${img.src.slice(-60)}`);
  const targets = [];
  for (const el of document.querySelectorAll('a[href], button, [role=button], [role=tab], [role=link]')) {
    if (!vis(el)) continue;
    if (!name(el)) fail.push(`no accessible name: ${desc(el)}`);
    targets.push(el);
  }
  // WCAG 2.5.8: a target under 24px passes when a 24px circle on its centre touches no other target.
  const centre = (el) => { const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height }; };
  const cs = targets.map(centre);
  cs.forEach((c, i) => {
    if (c.w >= 24 && c.h >= 24) return;
    if (getComputedStyle(targets[i]).display === 'inline' || targets[i].closest('p, td, dd, figcaption, small')) return;
    const crowded = cs.some((o, j) => j !== i && Math.hypot(o.x - c.x, o.y - c.y) < 24);
    // P2-12 (PM, 6 Dec): a crowded target under 24 px fails, as text under 12 px does
    if (crowded) fail.push(`target ${Math.round(c.w)}×${Math.round(c.h)}px crowded: ${desc(targets[i])} "${name(targets[i]).slice(0, 30)}"`);
  });
  for (const el of document.querySelectorAll('input:not([type=hidden]), select, textarea')) {
    if (!vis(el)) continue;
    const labelled = el.labels?.length || el.getAttribute('aria-label') || el.getAttribute('aria-labelledby') || el.getAttribute('title');
    if (!labelled) fail.push(`form control without label: ${desc(el)}${el.placeholder ? ' (placeholder is not a label)' : ''}`);
  }
  const ids = {}; for (const el of document.querySelectorAll('[id]')) ids[el.id] = (ids[el.id] || 0) + 1;
  for (const [id, n] of Object.entries(ids)) if (n > 1) fail.push(`duplicate id "${id}" ×${n}`);

  // contrast of every visible text node's element against its painted background
  const parse = (c) => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null; const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number); return { r: p[0], g: p[1], b: p[2], a: p[3] ?? 1 }; };
  const lum = ({ r, g, b }) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
  const blend = (top, under) => ({ r: top.r * top.a + under.r * (1 - top.a), g: top.g * top.a + under.g * (1 - top.a), b: top.b * top.a + under.b * (1 - top.a), a: 1 });
  const bgOf = (el) => {
    const layers = [];
    for (let e = el; e; e = e.parentElement) {
      const s = getComputedStyle(e);
      if (s.backgroundImage !== 'none' && !/gradient/.test(s.backgroundImage)) return null; // a picture: can't judge
      const c = parse(s.backgroundColor); if (c && c.a > 0) { layers.push(c); if (c.a >= 1) break; }
    }
    let bg = { r: 255, g: 255, b: 255, a: 1 };
    for (const c of layers.reverse()) bg = blend(c, bg);
    return bg;
  };
  const seen = new Set(); let low = 0; const lowSamples = [];
  // brand (Trace): the marker yellow is never a figure's own colour, as text or as a chart label; it
  // may only sit behind a figure as the highlight, with --marker-ink on it. Up and down stay green and red.
  const hex = (v) => { const m = /^#([0-9a-f]{6})$/i.exec((v || '').trim()); return m ? { r: parseInt(m[1].slice(0, 2), 16), g: parseInt(m[1].slice(2, 4), 16), b: parseInt(m[1].slice(4), 16), a: 1 } : null; };
  const marker = hex(getComputedStyle(document.documentElement).getPropertyValue('--marker'));
  const near = (c, m) => c && m && Math.abs(c.r - m.r) + Math.abs(c.g - m.g) + Math.abs(c.b - m.b) < 24;
  const FIGURE = /^[(−+\-]?\s?[$€£¥]?\s?\d[\d,.]*\s?(%|[KMBT]|bn|pp)?\)?$/;
  const yellow = [];
  for (const t of document.querySelectorAll('svg text')) if (FIGURE.test(t.textContent.trim()) && near(parse(getComputedStyle(t).fill), marker)) yellow.push(`chart label "${t.textContent.trim()}"`);
  // data marks are figures too: SVG chart shapes, empty HTML bars, and Chart.js datasets (canvas)
  const mark = (c) => near(parse(c) || hex(c), marker);
  for (const g of document.querySelectorAll('svg[role=img], svg.spark, svg[class*=chart]')) {
    for (const sh of g.querySelectorAll('rect, circle, ellipse, path, polyline, polygon, line')) {
      const cs = getComputedStyle(sh); if (cs.display === 'none' || cs.visibility === 'hidden') continue;
      if ((mark(cs.fill) || mark(cs.stroke)) && yellow.length < 6) yellow.push(`chart mark ${sh.tagName}.${sh.getAttribute('class') || ''} in svg.${g.getAttribute('class') || ''}`);
    }
  }
  for (const el of document.querySelectorAll('main *')) {
    if (!/(^|\s)(bar|bar-h|col|last|latest|hot|dot)(\s|$)/.test(typeof el.className === 'string' ? el.className : '') || el.textContent.trim() || el.closest('svg, .theme-pick') || /^(INPUT|SELECT|TEXTAREA|IMG|CANVAS)$/.test(el.tagName) || !vis(el)) continue;
    const cs = getComputedStyle(el); if (cs.maskImage && cs.maskImage !== 'none') continue; // the logo, drawn as a mask
    if (mark(cs.backgroundColor) && yellow.length < 6) yellow.push(`data mark ${desc(el)}`);
  }
  // the logo (a mask of mark.svg painted in --mark) must stand out from what it sits on: 3:1, as for any graphic
  for (const el of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(el); if (!/mark\.svg/.test(cs.maskImage || cs.webkitMaskImage || '') || !vis(el)) continue;
    const c = parse(cs.backgroundColor), bg = el.parentElement && bgOf(el.parentElement); if (!c || !bg) continue;
    const L1 = lum(blend(c, bg)), L2 = lum(bg), r = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
    if (r < 3) fail.push(`logo mark at ${r.toFixed(2)}:1 against its background (${desc(el)})`);
  }
  // a legend's key stands for a series, so it is a data mark too: an empty swatch inside a legend or key
  for (const el of document.querySelectorAll('main [class*=legend] *, main [class*=key] *')) {
    if (el.textContent.trim() || el.children.length || el.closest('svg') || !vis(el)) continue;
    const r = el.getBoundingClientRect(); if (r.width > 24 || r.height > 24) continue;
    const cs = getComputedStyle(el);
    if ((mark(cs.backgroundColor) || mark(cs.borderTopColor) && parseFloat(cs.borderTopWidth) >= 2) && yellow.length < 6) yellow.push(`legend swatch ${desc(el)}`);
  }
  // categorical series (a chart with 2+ series): neighbours must be told apart with normal vision (OKLab ΔE×100 >= 15)
  // and under protan, deutan and tritan simulation (>= 6, Machado 2009 at full severity), and each series must hold
  // 3:1 against the chart's background. Pairs: adjacent slots, plus all pairs among the first three (the palette's design).
  const lin = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  const CVDM = { protan: [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
    deutan: [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.01182, 0.04294, 0.968881]],
    tritan: [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.3039]] };
  const okl = (c, kind) => {
    let v = [lin(c.r), lin(c.g), lin(c.b)];
    if (kind) { const M = CVDM[kind]; v = M.map((row) => Math.min(1, Math.max(0, row[0] * v[0] + row[1] * v[1] + row[2] * v[2]))); }
    const l = Math.cbrt(0.4122214708 * v[0] + 0.5363325363 * v[1] + 0.0514459929 * v[2]), m = Math.cbrt(0.2119034982 * v[0] + 0.6806995451 * v[1] + 0.1073969566 * v[2]), q = Math.cbrt(0.0883024619 * v[0] + 0.2817188376 * v[1] + 0.6299787005 * v[2]);
    return [0.2104542553 * l + 0.793617785 * m - 0.0040720468 * q, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * q, 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * q];
  };
  const dE = (x, y, kind) => { const a = okl(x, kind), b = okl(y, kind); return 100 * Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]); };
  const series = [];
  // computed colours can come back as color(srgb r g b / a) from color-mix()
  const anyc = (v) => { const m = /color\(srgb ([\d.]+) ([\d.]+) ([\d.]+)(?: \/ ([\d.]+))?\)/.exec(v || ''); return m ? { r: m[1] * 255, g: m[2] * 255, b: m[3] * 255, a: m[4] == null ? 1 : +m[4] } : (parse(v || '') || hex(v)); };
  const judge = (name, cols, bg) => {
    const slots = Object.keys(cols).map(Number).sort((x, y) => x - y); if (slots.length < 2) return;
    const pairs = [];
    slots.forEach((k, i) => { if (i) pairs.push([slots[i - 1], k]); });
    slots.filter((k) => k < 3).forEach((k, i, f) => f.slice(i + 1).forEach((j) => { if (!pairs.some((p) => p[0] === k && p[1] === j)) pairs.push([k, j]); }));
    for (const [i, j] of pairs) {
      const n = dE(cols[i], cols[j]), cvd = Math.min(...['protan', 'deutan', 'tritan'].map((k) => dE(cols[i], cols[j], k)));
      if ((n < 15 || cvd < 6) && series.length < 6) series.push(`${name}: series ${i + 1} and ${j + 1} too alike (ΔE ${n.toFixed(1)} normal, ${cvd.toFixed(1)} colour-blind)`);
    }
    if (bg) for (const k of slots) { const c = blend(cols[k], bg), L1 = lum(c), L2 = lum(bg), r = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05); if (r < 3 && series.length < 6) series.push(`${name}: series ${k + 1} is ${r.toFixed(2)}:1 against its background`); }
  };
  for (const g of document.querySelectorAll('svg[role=img], svg[class*=chart]')) {
    if (!vis(g)) continue;
    const bg = bgOf(g), cols = {};
    for (const sh of g.querySelectorAll('[class]')) {
      const cl = typeof sh.className === 'string' ? sh.className : sh.className.baseVal, m = /\b(?:k|c)([0-7])\b/.exec(cl) || (g.classList.contains('multi') && /\bs([0-7])\b/.exec(cl));
      if (!m || cols[+m[1]]) continue;
      const cs = getComputedStyle(sh), paint = cs.fill && cs.fill !== 'none' && !/url/.test(cs.fill) ? cs.fill : cs.stroke;
      const c = anyc(paint); if (c && c.a > 0) cols[+m[1]] = bg ? blend(c, bg) : c;
    }
    judge('chart ' + (g.getAttribute('aria-label') || g.getAttribute('class') || '').slice(0, 40), cols, bg);
  }
  if (window.Chart && window.Chart.instances) for (const c of Object.values(window.Chart.instances)) {
    // datasets drawn in one exact colour (a low-to-high range as two lines) are one series
    const cols = {}, seenc = []; c.data.datasets.forEach((d, i) => { const v = [].concat(d.borderColor || [], d.backgroundColor || []).find((x) => typeof x === 'string'); const p = v && anyc(v); if (p && seenc.indexOf(v) < 0) { seenc.push(v); cols[i] = p; } });
    judge('chat chart', cols, bgOf(c.canvas));
  }
  if (window.Chart && window.Chart.instances) for (const c of Object.values(window.Chart.instances)) for (const d of c.data.datasets) {
    for (const k of ['backgroundColor', 'borderColor', 'pointBackgroundColor', 'pointBorderColor']) for (const v of [].concat(d[k] || [])) if (typeof v === 'string' && mark(v) && yellow.length < 6) yellow.push(`chart dataset "${d.label}" ${k}`);
  }
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, { acceptNode: (n) => n.textContent.trim() ? 1 : 2 });
  const stray = [];
  while (walker.nextNode()) {
    // a null or undefined child handed to the DOM prints itself: "null" on the page is always a bug
    const raw = walker.currentNode.textContent.trim(), pe = walker.currentNode.parentElement;
    if (/^(null|undefined|NaN)$/.test(raw) && pe && !pe.closest('pre, code') && stray.length < 4) stray.push(`"${raw}" in ${desc(pe)}`);
    const el = walker.currentNode.parentElement; if (!el || seen.has(el) || !vis(el)) continue; seen.add(el);
    if (FIGURE.test(raw) && near(parse(getComputedStyle(el).color), marker) && yellow.length < 6) yellow.push(`"${raw}" in ${desc(el)}`);
    if (el.closest('[aria-hidden=true], .sr-only, .visually-hidden, svg')) continue;
    const s = getComputedStyle(el); if (+s.opacity === 0) continue;
    const fg = parse(s.color); const bg = bgOf(el); if (!fg || !bg) continue;
    const c = blend(fg, bg); const L1 = lum(c), L2 = lum(bg);
    const ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
    const size = parseFloat(s.fontSize), bold = +s.fontWeight >= 700;
    const need = size >= 24 || (bold && size >= 18.66) ? 3 : 4.5;
    const disabled = el.closest('[disabled], [aria-disabled=true]');
    if (ratio < need && !disabled) { low++; if (lowSamples.length < 6) lowSamples.push(`${ratio.toFixed(2)}:1 "${el.textContent.trim().slice(0, 32)}" (${desc(el)})`); }
    if (size < 12 && !el.closest('pre, code')) fail.push(`text ${size}px: "${el.textContent.trim().slice(0, 30)}"`);
  }
  if (low) fail.push(`${low} text element(s) under AA contrast, e.g. ${lowSamples.join('; ')}`);
  if (stray.length) fail.push(`stray text: ${stray.join('; ')}`);
  // every number is a door, on every theme: a figure that links (an <a> or a provenance door) shows its underline
  const bare = [];
  for (const a of document.querySelectorAll('a[href], button.door')) {
    const t = a.textContent.trim(); if (!FIGURE.test(t) || !vis(a) || a.closest('svg')) continue;
    const cs = getComputedStyle(a), dc = anyc(cs.textDecorationColor);
    if (!/underline/.test(cs.textDecorationLine) || (dc && dc.a === 0)) { if (bare.length < 4) bare.push(`"${t}" (${desc(a)})`); }
  }
  if (bare.length) fail.push(`figure link without a visible underline: ${bare.join('; ')}`);
  if (yellow.length) fail.push(`figure in the marker yellow (only the highlight may be yellow): ${yellow.join('; ')}`);
  if (series.length) fail.push(`chart series hard to tell apart: ${series.join('; ')}`);

  if (document.documentElement.scrollWidth > innerWidth + 1) {
    const wide = [...document.querySelectorAll('body *')].filter((e) => { const r = e.getBoundingClientRect(); return r.right > innerWidth + 1 && vis(e) && !e.closest('[data-scroll-x], pre, table, .table-scroll'); }).slice(0, 3).map(desc);
    fail.push(`page scrolls sideways (${document.documentElement.scrollWidth}px > ${innerWidth}px): ${wide.join(', ')}`);
  }

  // chat is v2 (owner, 23 Dec): while /v1/stats says chat is off (no html.chat-on), no link, button or tab leads into
  // it: not on screen, and not in the header's menus or the footer either, which a click or the phone menu opens
  if (!document.documentElement.classList.contains('chat-on') && !/^\/chat\//.test(location.pathname)) {
    const ways = [...document.querySelectorAll('a, button, [role="tab"], [role="button"]')].filter((e) => {
      const into = /^\/chat(\/|\?|$)/.test(e.getAttribute('href') || '') || /Financial Chat|Ask about/.test(e.textContent || '');
      if (!into) return false;
      const off = getComputedStyle(e).display === 'none' || (e.parentElement && e.parentElement.tagName === 'LI' && getComputedStyle(e.parentElement).display === 'none');
      return !off && (vis(e) || !!e.closest('.site-nav, .site-foot, footer'));
    });
    if (ways.length) fail.push(`chat is off, yet ${ways.length} way(s) into it: ${ways.slice(0, 3).map((e) => desc(e) + ' "' + (e.textContent || '').trim().slice(0, 30) + '"').join('; ')}`);
  }

  const html = document.documentElement.outerHTML;
  for (const bad of ['data.sec.gov', 'efts.sec.gov', 'api.gleif.org', 'registers.esma.europa.eu', 'fca-firds', 'first_detected_at', 'source_updated_at']) {
    if (html.includes(bad)) fail.push(`forbidden source reference in page: ${bad}`);
  }
  return { fail, warn: [...new Set(warn)].slice(0, 12), title: document.title };
}

// every /v1/ request a page sent that reached the server (a stub's answers never do), by class: stats, public, demo
// (the demo key), keyed (any other key), other
const apiLog = [], viewNeed = {};
const apiClass = (url, headers) => { const u = new URL(url), k = (headers || {})['X-API-Key'] || (headers || {})['x-api-key'] || '';
  return /^\/v1\/stats\b/.test(u.pathname) ? 'stats' : /^\/v1\/public\//.test(u.pathname) ? 'public' : (k === 'demo' || u.searchParams.get('api_key') === 'demo') ? 'demo' : k ? 'keyed' : 'other'; };
const inLast = (cls, ms) => { const t = Date.now() - ms; let n = 0; for (let i = apiLog.length - 1; i >= 0 && apiLog[i].t >= t; i--) if (apiLog[i].cls === cls) n++; return n; };
async function pace() {
  for (let waited = 0; waited < 120000; waited += 1000) {
    if (Object.entries(RPM).every(([c, b]) => inLast(c, 60000) + Math.min(b, viewNeed[c] || 3) <= b)) return waited;
    await sleep(1000);
  }
  return 120000;
}
async function view(page, theme, width, slot = {}) {
    // every page view gets its own browser context, so storage set by one check never leaks into the next
    const { browserContextId } = await send('Target.createBrowserContext', {}); slot.browserContextId = browserContextId;
    // a page's downloads (Download CSV) never reach the disk: the checks read what was saved from the page itself
    await send('Browser.setDownloadBehavior', { behavior: 'deny', browserContextId }).catch(() => {});
    const { targetId } = await send('Target.createTarget', { url: 'about:blank', browserContextId }); slot.targetId = targetId;
    const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true });
    const errors = [], netErr = new Map(), res0 = []; let status = 0; // netErr: a resource-load error line -> its request (url, id)
    listeners.push({ session: sessionId, method: 'Runtime.exceptionThrown', fn: (p) => errors.push('JS: ' + (p.exceptionDetails.exception?.description || p.exceptionDetails.text).split('\n')[0]) });
    listeners.push({ session: sessionId, method: 'Log.entryAdded', fn: (p) => { if (p.entry.level !== 'error') return; const t = (/Content Security Policy/.test(p.entry.text) ? 'CSP: ' : 'console: ') + p.entry.text.slice(0, 200) + (p.entry.source === 'network' && p.entry.url ? ' [' + p.entry.url.replace(/^https?:\/\/[^/]+/, '') + ']' : ''); errors.push(t); if (p.entry.source === 'network') netErr.set(t, { url: p.entry.url || '', id: p.entry.networkRequestId }); } });
    listeners.push({ session: sessionId, method: 'Runtime.consoleAPICalled', fn: (p) => { if (p.type === 'error') errors.push('console.error: ' + p.args.map((a) => a.value ?? a.description ?? '').join(' ').slice(0, 200)); } });
    // every API answer the page got, so a failing live check can say what the page was given (PM, 11 Dec)
    const api = [], sent = new Map(); // and every API request sent, so one still unanswered shows as pending
    const stubbed = new Set(), mine = []; // network ids a stub answered; this view's API requests, for the log
    listeners.push({ session: sessionId, method: 'Network.requestWillBeSent', fn: (p) => { if (/\/v1\//.test(p.request.url)) { sent.set(p.requestId, { url: p.request.url, t: Date.now() }); if (new URL(p.request.url).origin === new URL(base).origin) mine.push({ id: p.requestId, t: Date.now(), cls: apiClass(p.request.url, p.request.headers) }); } } });
    listeners.push({ session: sessionId, method: 'Network.responseReceived', fn: (p) => { if (p.type === 'Document') status = p.response.status; sent.delete(p.requestId); if (/\/v1\//.test(p.response.url)) api.push({ id: p.requestId, url: p.response.url, status: p.response.status }); } });
    // privacy (P-01b): every request the page makes, with the headers actually sent (Referer included), from the first one
    const reqs = [];
    // every request the view makes (URL and id), for the three.js, origin, request and weight rules
    const allReq = [];
    listeners.push({ session: sessionId, method: 'Network.requestWillBeSent', fn: (p) => allReq.push(p.request.url) });
    if (page.privacy) {
      listeners.push({ session: sessionId, method: 'Network.requestWillBeSent', fn: (p) => reqs.push({ id: p.requestId, t: Date.now(), url: p.request.url, ref: p.request.headers.Referer || '', body: p.request.postData || '' }) });
      listeners.push({ session: sessionId, method: 'Network.requestWillBeSentExtraInfo', fn: (p) => { const h = p.headers || {}; reqs.push({ id: p.requestId, t: Date.now(), extra: true, url: '', ref: h.Referer || h.referer || '', body: '' }); } });
    }
    for (const d of ['Page', 'Runtime', 'Log', 'Network']) await send(d + '.enable', {}, sessionId);
    const mobile = width < 600;
    // height: a window other than 900 (844 on a phone), e.g. 1366 x 768 (the owner's one-screen pricing, 14 Dec)
    // or the window pages.json's "heights" gives that width (1280 is the owner's 1280 x 720 laptop, 22 Dec)
    await send('Emulation.setDeviceMetricsOverride', { width, height: page.height || (config.heights || {})[width] || (mobile ? 844 : 900), deviceScaleFactor: page.dpr || 1, mobile }, sessionId);
    if (page.cpuThrottle) await send('Emulation.setCPUThrottlingRate', { rate: page.cpuThrottle }, sessionId);
    // scheme (P2-8): the reader's system colour scheme, emulated before the page loads ("light" checks pages that follow it)
    // motion (G-2): "reduce" emulates prefers-reduced-motion before the page loads, with the scheme when both are set
    const feats = [page.scheme && { name: 'prefers-color-scheme', value: page.scheme }, page.motion && { name: 'prefers-reduced-motion', value: page.motion }].filter(Boolean);
    if (feats.length) await send('Emulation.setEmulatedMedia', { features: feats }, sessionId);
    // block: URL patterns this view cannot load (a fallback under test, e.g. the vendored three.js for the home hero's plain
    // version); the browser's resulting net::ERR_BLOCKED_BY_CLIENT lines are excused for the patterns named, and only those
    if (page.block) await send('Network.setBlockedURLs', { urls: page.block }, sessionId);
    // init: a script run at the start of every document this view opens (a navigation from the page included), before the
    // page's own, e.g. one that records each frame's scroll position, so a check can say what was painted on arrival
    if (page.init) await send('Page.addScriptToEvaluateOnNewDocument', { source: page.init }, sessionId);
    if (theme) await send('Page.addScriptToEvaluateOnNewDocument', { source: `try{localStorage.setItem('prv-theme',${JSON.stringify(theme)})}catch(e){}` }, sessionId);
    // a page may preset browser storage and stub API responses, to check states without writing data
    // "@ui-test-key" is the ui test key, read from ~/.config/provenance/ui-test-key at run time: never in this file, a URL,
    // a log or a screenshot (a page that uses it saves no screenshot); without the file the page is skipped, and said so
    const keyed = page.storage && Object.values(page.storage).includes('@ui-test-key');
    let testKey = null;
    if (keyed) { try { testKey = readFileSync(join(homedir(), '.config/provenance/ui-test-key'), 'utf8').trim(); } catch { testKey = null; } }
    if (keyed && !testKey) res0.push('needs the ui test key (~/.config/provenance/ui-test-key)');
    if (page.storage) await send('Page.addScriptToEvaluateOnNewDocument', { source: `try{${Object.entries(page.storage).map(([k, v]) => `localStorage.setItem(${JSON.stringify(k)},${JSON.stringify(v === '@ui-test-key' ? testKey || '' : v)})`).join(';')}}catch(e){}` }, sessionId);
    // which requests each stub answered (by index): a stub nothing hit means the check never saw its sample
    const stubHits = new Map();
    // slow: [{match, ms}] holds the live API requests that match back by ms, as a cold server answers them (a page that
    // must still land where it should when a section draws late); not with stubs
    if (page.slow && !page.stubs) {
      await send('Fetch.enable', { patterns: [{ urlPattern: '*/v1/*', requestStage: 'Request' }] }, sessionId);
      listeners.push({ session: sessionId, method: 'Fetch.requestPaused', fn: (ev) => {
        const sl = page.slow.find((x) => new RegExp(x.match).test(ev.request.url)), go = () => send('Fetch.continueRequest', { requestId: ev.requestId }, sessionId).catch(() => {});
        if (sl) { sl.hit = true; setTimeout(go, sl.ms); } else go();
      } });
    }
    if (page.cut) {
      // the document cut where the text ends (QA F-050: the Explorer with its HTML up to the opening tag of #explore)
      if (page.stubs) res0.push('cut and stubs cannot be combined');
      await send('Fetch.enable', { patterns: [{ urlPattern: '*', resourceType: 'Document', requestStage: 'Response' }] }, sessionId);
      listeners.push({ session: sessionId, method: 'Fetch.requestPaused', fn: async (ev) => {
        try {
          const got = await send('Fetch.getResponseBody', { requestId: ev.requestId }, sessionId);
          const html = got.base64Encoded ? Buffer.from(got.body, 'base64').toString() : got.body, at = html.indexOf(page.cut);
          if (at < 0) { res0.push('cut: text not in the page: ' + page.cut); send('Fetch.continueRequest', { requestId: ev.requestId }, sessionId).catch(() => {}); return; }
          send('Fetch.fulfillRequest', { requestId: ev.requestId, responseCode: ev.responseStatusCode, responseHeaders: ev.responseHeaders, body: Buffer.from(html.slice(0, at + page.cut.length)).toString('base64') }, sessionId);
        } catch { send('Fetch.continueRequest', { requestId: ev.requestId }, sessionId).catch(() => {}); }
      } });
    }
    if (page.stubs) {
      // a stub either replaces a response (body) or adds fields to the real one (merge, at the response stage)
      await send('Fetch.enable', { patterns: [{ urlPattern: '*/v1/*', requestStage: 'Request' }, { urlPattern: '*/v1/*', requestStage: 'Response' }, { urlPattern: '*/openapi.json*', requestStage: 'Request' }, { urlPattern: '*/openapi.json*', requestStage: 'Response' }, { urlPattern: '*/plans.json*', requestStage: 'Request' }, { urlPattern: '*/plans.json*', requestStage: 'Response' }] }, sessionId);
      listeners.push({ session: sessionId, method: 'Fetch.requestPaused', fn: async (ev) => {
        const stub = page.stubs.find((st) => new RegExp(st.match).test(ev.request.url));
        const atResponse = ev.responseStatusCode !== undefined;
        const late = stub && (stub.merge || stub.transform);
        if (!stub || (late ? !atResponse : atResponse)) { send('Fetch.continueRequest', { requestId: ev.requestId }, sessionId).catch(() => {}); return; }
        let payload = stub.body;
        if (late) {
          try {
            const got = await send('Fetch.getResponseBody', { requestId: ev.requestId }, sessionId);
            payload = JSON.parse(got.base64Encoded ? Buffer.from(got.body, 'base64').toString() : got.body);
            if (stub.merge) payload = Object.assign(payload, stub.merge);
            // transform: the body of a function of the parsed response (b) that returns it; from pages.json only
            if (stub.transform) payload = new Function('b', stub.transform)(payload);
          } catch { send('Fetch.continueRequest', { requestId: ev.requestId }, sessionId).catch(() => {}); return; }
        }
        // text: a raw body (a CSV file) with its own type, instead of JSON
        const si = page.stubs.indexOf(stub), hit = stubHits.get(si) || new Set();
        hit.add(new URL(ev.request.url).pathname); stubHits.set(si, hit);
        const body = Buffer.from(stub.text != null ? stub.text : JSON.stringify(payload)).toString('base64');
        if (ev.networkId) stubbed.add(ev.networkId);
        send('Fetch.fulfillRequest', { requestId: ev.requestId, responseCode: stub.status || (late ? ev.responseStatusCode : 200), responseHeaders: [{ name: 'Content-Type', value: stub.text != null ? stub.type || 'text/csv' : 'application/json' }], body }, sessionId).catch(() => {});
      } });
    }
    const loaded = new Promise((r) => listeners.push({ session: sessionId, method: 'Page.loadEventFired', fn: r }));
    await send('Page.navigate', { url: base + page.path }, sessionId);
    await Promise.race([loaded, sleep(20000)]);
    // live fetches and reveals: wait until a visible h1 is on the page (up to 8 s), then settle
    for (let t = 0; t < 32; t++) {
      // a page that navigates itself (a redirect) answers "Inspected target navigated or closed" mid-evaluate: wait on
      const r0 = await send('Runtime.evaluate', { expression: `[...document.querySelectorAll('h1')].some(h => h.getBoundingClientRect().height > 0 && getComputedStyle(h).visibility !== 'hidden')`, returnByValue: true }, sessionId).catch(() => null);
      if (r0?.result?.value) break;
      await sleep(250);
    }
    // settle on a condition, not a clock (PM, 11 Dec): no API request unanswered and no finite animation running, for
    // 200 ms, at most the 900 ms it used to wait for every view (an endless animation does not hold it)
    const busy = async () => sent.size > 0 || !!((await send('Runtime.evaluate', { expression: `document.getAnimations().some((a) => a.playState === 'running' && isFinite(a.effect && a.effect.getComputedTiming().endTime))`, returnByValue: true }, sessionId).catch(() => null)) || {}).result?.value;
    for (let t = 0, quiet = 0; t < 900; t += 100) { quiet = (await busy()) ? 0 : quiet + 100; if (quiet >= 200) break; await sleep(100); }
    // when the settle ended, in the page's clock, so a check can prove it waited for a late answer
    await send('Runtime.evaluate', { expression: 'window.__uiSettledAt = performance.now()' }, sessionId).catch(() => {});
    // waitFor: content drawn late (a chart behind a lazy script) is audited once it is there, up to 8 s more
    if (page.waitFor) for (let t = 0; t < 32; t++) { const w = await send('Runtime.evaluate', { expression: page.waitFor, returnByValue: true }, sessionId).catch(() => null); if (w && w.result && w.result.value) break; await sleep(250); }
    // reveal: a section that loads as the reader nears it (PM, 15 Dec) is scrolled into view, as a reader would, before
    // it is audited: wait until it no longer holds its place (co-wait, ov-wait) and the page is quiet again, up to 8 s
    if (page.reveal) {
      await send('Runtime.evaluate', { expression: `(()=>{const e=document.querySelector(${JSON.stringify(page.reveal)});if(e)e.scrollIntoView({block:'start'})})()` }, sessionId).catch(() => {});
      for (let t = 0, quiet = 0; t < 8000; t += 100) {
        const w = await send('Runtime.evaluate', { returnByValue: true, expression: `(()=>{const e=document.querySelector(${JSON.stringify(page.reveal)});return !!e&&!e.classList.contains('co-wait')&&!e.classList.contains('ov-wait')})()` }, sessionId).catch(() => null);
        quiet = w && w.result && w.result.value && !(await busy()) ? quiet + 100 : 0; if (quiet >= 300) break; await sleep(100);
      }
      // the section loaded at its own height, not its placeholder's: bring it into view again, as a reader's scroll would
      // end, so what is audited is where a reader would be (the first scroll was to the placeholder), then settle
      await send('Runtime.evaluate', { expression: `(()=>{const e=document.querySelector(${JSON.stringify(page.reveal)});if(e)e.scrollIntoView({block:'start'})})()` }, sessionId).catch(() => {});
      for (let t = 0, quiet = 0; t < 2000; t += 100) { quiet = (await busy()) ? 0 : quiet + 100; if (quiet >= 200) break; await sleep(100); }
      // loudly, never a silent pass on an empty section (PM, 17 Dec): loaded, shown and with a height
      const ok = await send('Runtime.evaluate', { returnByValue: true, expression: `(()=>{const e=document.querySelector(${JSON.stringify(page.reveal)});if(!e)return 'no element';if(e.classList.contains('co-wait')||e.classList.contains('ov-wait'))return 'still waiting after 8 s';if(e.hidden||e.getBoundingClientRect().height<8)return 'empty or hidden';return ''})()` }, sessionId).catch(() => null);
      const why = ok && ok.result ? ok.result.value : 'could not be read';
      if (why) res0.push(`reveal: ${page.reveal} did not load (${why})`);
    }
    // a cut page is half a page by design: the page-wide rules (one main, the footer, headings) are not asked of it
    const r = page.cut ? { result: { value: { fail: [], warn: [] } } } : await send('Runtime.evaluate', { expression: `(${audit})()`, returnByValue: true }, sessionId);
    const res = r.result?.value || { fail: ['audit crashed: ' + (r.exceptionDetails?.exception?.description || '?')], warn: [] };
    res.fail.unshift(...res0);
    const want = page.status || 200;
    if (status !== want) res.fail.unshift(`HTTP ${status} (want ${want})`);
    const allowed = (page.allowConsole || []).map((p) => new RegExp(p));
    // allowHttp: [{status, url, code}] excuses Chrome's resource-load line for one documented API answer only: the
    // line's status, the request's URL and its JSON body's error.code must all match (e.g. 404 on /changes with
    // changes_not_available); any other failed request on the page still fails. allowConsole is not for status lines.
    const excused = new Set();
    for (const [line, req] of netErr) {
      const st = +((/status of (\d{3})/.exec(line) || [])[1]);
      const rules = (page.allowHttp || []).filter((a) => a.status === st && new RegExp(a.url).test(req.url));
      if (!rules.length || !req.id) continue;
      const got = await send('Network.getResponseBody', { requestId: req.id }, sessionId).catch(() => null);
      let code = null; try { code = JSON.parse(got.base64Encoded ? Buffer.from(got.body, 'base64').toString() : got.body).error.code; } catch {}
      if (rules.some((a) => a.code === code)) excused.add(line);
    }
    res.fail.push(...[...new Set(errors)].filter((e) => !excused.has(e) && !(want === 404 && /404/.test(e)) && !allowed.some((re) => re.test(e))));
    // privacy: type into the field as a reader would (real key input), then no request may follow, and no request since
    // the first (load included, for a price opened from a link) may carry the value in its URL, Referer or body; nor may
    // browser storage, cookies or the address bar
    if (page.privacy) {
      const P = page.privacy, needles = P.needles || [P.value];
      if (P.input) {
        const f = await send('Runtime.evaluate', { returnByValue: true, expression: `(()=>{const i=document.querySelector(${JSON.stringify(P.input)});if(!i)return false;i.scrollIntoView({block:'center'});i.focus();return document.activeElement===i})()` }, sessionId);
        if (!(f.result && f.result.value)) res.fail.push('privacy: no field ' + P.input);
        // the page's own requests answered before typing (up to the 1.5 s it used to wait), so they are not counted as typing's
        for (let t = 0, quiet = 0; t < 1500 && quiet < 300; t += 100) { quiet = sent.size > 0 ? 0 : quiet + 100; await sleep(100); }
        const before = reqs.filter((q) => !q.extra).length, at = Date.now();
        for (const ch of String(P.value)) { await send('Input.dispatchKeyEvent', { type: 'keyDown', key: ch, text: ch }, sessionId); await send('Input.dispatchKeyEvent', { type: 'keyUp', key: ch }, sessionId); await sleep(60); }
        await sleep(2500);
        // a same-origin static file loaded lazily (no query string) carries no value; every request is still checked for the value below
        const quiet = (u) => { try { const x = new URL(u); return x.origin === new URL(base).origin && !x.search && /\.(m?js|css|woff2?|svg|png|avif|webp|jpe?g)$/.test(x.pathname); } catch { return false; } };
        const after = reqs.filter((q) => !q.extra && q.t >= at && !quiet(q.url));
        if (after.length) res.fail.push(`privacy: ${after.length} request(s) after typing: ` + after.slice(0, 3).map((q) => q.url.replace(/^https?:\/\/[^/]+/, '')).join(', '));
        if (reqs.filter((q) => !q.extra).length < before) res.fail.push('privacy: request log broken');
        if (P.expect) { const r3 = await send('Runtime.evaluate', { returnByValue: true, expression: P.expect }, sessionId); if (!(r3.result && r3.result.value)) res.fail.push('privacy: the typed value did not take effect'); }
      }
      const leaks = reqs.filter((q) => needles.some((n) => (q.url + ' ' + q.ref + ' ' + q.body).includes(n)));
      if (leaks.length) res.fail.push(`privacy: ${leaks.length} request(s) carry the value: ` + leaks.slice(0, 3).map((q) => (q.url || '(headers of ' + q.id + ')').replace(/^https?:\/\/[^/]+/, '') + (q.ref ? ' referer ' + q.ref.replace(/^https?:\/\/[^/]+/, '') : '')).join(', '));
      const st = await send('Runtime.evaluate', { returnByValue: true, expression: `(()=>{let o='';try{for(const s of [localStorage,sessionStorage])for(let i=0;i<s.length;i++)o+=s.key(i)+'='+s.getItem(s.key(i))+';'}catch(e){}return o+document.cookie+' '+(${P.input ? 'location.href' : "''"})})()` }, sessionId);
      const kept = (st.result && st.result.value) || '';
      if (needles.some((n) => kept.includes(n))) res.fail.push('privacy: the value is in storage, a cookie or the address bar');
    }
    // a mark that explains itself must land on its entry: /docs/flags/#x with x an id on that page
    const fl = await send('Runtime.evaluate', { expression: `[...document.querySelectorAll('a[href^="/docs/flags/#"]')].map((a) => a.getAttribute('href').slice(13))`, returnByValue: true }, sessionId).catch(() => null);
    for (const id of new Set((fl && fl.result && fl.result.value) || [])) if (!flagIds.has(id)) res.fail.push('link to /docs/flags/#' + id + ': no such entry');
    // only live markets are claimed (P0-1): Canadian listings come from no source (the TMX and CSE lists are
    // not used), so no page may name Canada as a listings market or the TMX or CSE, hidden text (menus, other views),
    // meta descriptions and select options included. Exempt, sentence by sentence (PM, 6 Dec):
    //   site/legal/terms/index.html:106 "listing events in Canada, the UK and the EU": the owner's terms text, raised with them
    //   site/legal/data-sources/index.html:114 "Exchange directories (TMX, CSE and others) are not used": says they are not used
    const EXEMPT = { '/legal/terms/': ['listing events in Canada, the UK and the EU'], '/legal/data-sources/': ['Exchange directories (TMX, CSE and others) are not used'] }[page.path.replace(/[?#].*$/, '')] || [];
    {
      const cl = await send('Runtime.evaluate', { returnByValue: true, expression: `(() => {
        const t = [], w = document.createTreeWalker(document.documentElement, NodeFilter.SHOW_TEXT);
        for (let n; (n = w.nextNode());) if (!/^(SCRIPT|STYLE|NOSCRIPT)$/.test(n.parentNode.nodeName)) t.push(n.nodeValue);
        document.querySelectorAll('meta[content]').forEach((m) => t.push(m.content));
        document.querySelectorAll('option').forEach((o) => t.push('option ' + o.value));
        const s = ${JSON.stringify(EXEMPT)}.reduce((x, e) => x.split(e).join(' '), t.join(' ').replace(/\\s+/g, ' ')), hits = [];
        for (const re of [/\\b(TMX|CSE)\\b[^.]{0,30}/g, /Canad(a|ian)[^.]{0,40}\\b(listings?|venues?)\\b/gi, /\\blistings?\\b[^.]{0,40}Canad(a|ian)/gi, /option canada\\b/g]) for (const m of s.matchAll(re)) hits.push(m[0]);
        return hits.slice(0, 3); })()` }, sessionId).catch(() => null);
      for (const h of (cl && cl.result && cl.result.value) || []) res.fail.push('claims a market not live: "' + h.trim() + '"');
    }
    // every CSS custom property read without a fallback is defined somewhere the page loads (a stylesheet rule, a
    // style element a script added, an inline style): a removed token that something still reads fails here
    const cv = await send('Runtime.evaluate', { returnByValue: true, expression: `(() => {
      const def = new Set(), use = new Set();
      const scan = (t) => { for (const m of t.matchAll(/(--[\\w-]+)\\s*:/g)) def.add(m[1]); for (const m of t.matchAll(/var\\(\\s*(--[\\w-]+)\\s*\\)/g)) use.add(m[1]); };
      const walk = (rs) => { for (const r of rs) { if (r.cssRules) walk(r.cssRules); if (r.style) scan(r.style.cssText); } };
      for (const sh of document.styleSheets) { try { walk(sh.cssRules); } catch (e) {} }
      document.querySelectorAll('[style]').forEach((e) => scan(e.getAttribute('style')));
      return [...use].filter((u) => !def.has(u)).sort(); })()` }, sessionId).catch(() => null);
    for (const u of (cv && cv.result && cv.result.value) || []) res.fail.push('CSS custom property read but never defined: ' + u);
    // one mapping version (P0-3): every [data-mapping] and every "mapping version X" in the page's prose says what
    // /v1/stats says, and the changelog has its entry. A live API response (playground, docs) shows each fact's stored
    // version as data, and a figure's own rules read "version X (this figure)"; neither is checked against it
    if (statsMapping) {
      const mv = await send('Runtime.evaluate', { returnByValue: true, expression: `(() => {
        const t = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
        for (let n; (n = w.nextNode());) if (!/^(SCRIPT|STYLE)$/.test(n.parentNode.nodeName)) t.push(n.nodeValue);
        const s = t.join(''), out = [...document.querySelectorAll('[data-mapping]')].map((e) => e.textContent);
        for (const m of s.matchAll(/mapping version (\\d+\\.\\d+\\.\\d+)/gi)) out.push(m[1]);
        return { out, log: [...document.querySelectorAll('#mapping time')].map((e) => e.textContent.split(' ')[0]) }; })()` }, sessionId).catch(() => null);
      const v = (mv && mv.result && mv.result.value) || { out: [], log: [] };
      // a sample hard-coded in the page as served (not a live response) must not name its own version either
      const pu = new URL(base + page.path), pk = pu.pathname + pu.search;
      if (!linkCache.has(pk)) linkCache.set(pk, fetch(base + pk, { headers: { Accept: 'text/html' } }).then(async (r) => ({ status: r.status, html: r.ok ? await r.text() : '' })).catch(() => ({ status: 0, html: '' })));
      for (const m of ((await linkCache.get(pk)).html || '').matchAll(/mapping_version"?(?:<\/span>)?\s*:\s*(?:<span[^>]*>)?"(\d+\.\d+\.\d+)"/g)) v.out.push(m[1]);
      if (/^\/changelog\//.test(page.path)) { if (!v.log.includes(statsMapping)) res.fail.push(`changelog: no entry for mapping ${statsMapping} (from /v1/stats)`); }
      else for (const x of new Set(v.out)) if (x !== statsMapping) res.fail.push(`mapping version ${x || '(empty)'} on the page, ${statsMapping} in /v1/stats`);
    }
    // holdMs: wait this long before the expectations (a check on what a page does over time, e.g. polling)
    if (page.holdMs) await sleep(page.holdMs);
    // page-specific expectations: each a JS expression that must be true once the page has settled
    // an expectation with "media" (P2-1: "print") is checked under that emulated media, then the screen comes back
    for (const ex of page.expect || []) {
      let okEx = false;
      if (ex.media) await send('Emulation.setEmulatedMedia', { media: ex.media }, sessionId);
      // press: {focus, key}: focus that element and press a real key (keyboard access, which a scripted click cannot prove)
      if (ex.press) {
        await send('Runtime.evaluate', { expression: `(document.querySelector(${JSON.stringify(ex.press.focus)})||{focus(){}}).focus()` }, sessionId);
        // a named key (arrows, Home, End, Escape, Tab) is sent without text (QA F-073: tab rows by keyboard)
        const k = ex.press.key || 'Enter', code = { Enter: 13, ' ': 32, ArrowLeft: 37, ArrowUp: 38, ArrowRight: 39, ArrowDown: 40, Home: 36, End: 35, Escape: 27, Tab: 9 }[k] || 0;
        await send('Input.dispatchKeyEvent', Object.assign({ type: 'keyDown', key: k, code: k === ' ' ? 'Space' : k, windowsVirtualKeyCode: code }, k === 'Enter' ? { text: '\r' } : k.length === 1 ? { text: k } : {}), sessionId);
        await send('Input.dispatchKeyEvent', { type: 'keyUp', key: k, code: k === ' ' ? 'Space' : k, windowsVirtualKeyCode: code }, sessionId);
      }
      for (let t = 0; t < 20 && !okEx; t++) {
        const r1 = await send('Runtime.evaluate', { expression: ex.js, returnByValue: true }, sessionId).catch(() => null);
        okEx = !!(r1 && r1.result && r1.result.value);
        if (!okEx) await sleep(250);
      }
      if (ex.media) await send('Emulation.setEmulatedMedia', { media: '' }, sessionId);
      if (!okEx) res.fail.push('expectation failed: ' + ex.label);
    }
    // the requests the view made, after its expectations (which may load more): one three.js only, on every view
    {
      const urls = allReq.filter((u) => /^https?:/.test(u)), self = new URL(base).origin;
      const threes = [...new Set(urls.map((u) => (/\/vendor\/three\/([^/]+)\//.exec(new URL(u).pathname) || [])[1]).filter(Boolean))];
      if (threes.length > 1) res.fail.push('two copies of three.js requested: ' + threes.join(' and '));
      // gl.js, the 2D-era three.js view, is unreferenced since the 3D view (22 Dec) and stays only until deletions land
      for (const u of new Set(urls.filter((x) => /\/graph\/gl\.js(\?|$)/.test(new URL(x).pathname + new URL(x).search)))) res.fail.push('request for the retired graph/gl.js: ' + u.replace(self, ''));
      if (page.selfOnly) for (const u of new Set(urls.filter((x) => new URL(x).origin !== self))) res.fail.push('request to another origin: ' + u.slice(0, 120));
      for (const re of page.reqMust || []) if (!urls.some((u) => new RegExp(re).test(u))) res.fail.push('no request matched ' + re);
      for (const re of page.reqNot || []) for (const u of new Set(urls.filter((x) => new RegExp(re).test(x)))) res.fail.push('request that must not be made (' + re + '): ' + u.replace(self, '').slice(0, 120));
      if (page.gzBudget) {
        const paths = [...new Set(urls.filter((u) => new URL(u).origin === self).map((u) => new URL(u).pathname).filter((x) => new RegExp(page.gzBudget.match).test(x)))].sort();
        let total = 0; const rows = [];
        for (const x of paths) { const body = await fetch(base + x).then((r) => (r.ok ? r.arrayBuffer() : null)).catch(() => null); if (!body) { res.fail.push('gzBudget: could not read ' + x); continue; } const n = gzipSync(Buffer.from(body), { level: 9 }).length; total += n; rows.push(x + ' ' + n); }
        (res.info = res.info || []).push(`gzBudget ${page.gzBudget.match}: ${total} bytes gzipped over ${paths.length} files (${rows.join(', ')})`);
        if (!paths.length) res.fail.push('gzBudget: no request matched ' + page.gzBudget.match);
        if (total > page.gzBudget.max) res.fail.push(`gzBudget: ${total} bytes gzipped, over ${page.gzBudget.max}`);
      }
    }
    // every in-site link resolves (P0-2): its page answers below 400, and an anchor (#x) names an element id on
    // that page (this page's live DOM, or another page's HTML as served). After the expectations, so links an
    // expectation reveals (an error state's way out) are checked too. Fragments that carry state (#price=, #/x, #id:run)
    // and the script-routed pages' fragments (/app/, /chat/, /playground/) are not anchors. API paths are not pages.
    // A chat link the shell hides (chat off: /chat/ is a 404 by design) is not a link the reader can follow.
    const lk = await send('Runtime.evaluate', { returnByValue: true, expression: `[...document.querySelectorAll('a[href]')].filter((a) => !(a.matches('a[href^="/chat/"]') && getComputedStyle(a).display === 'none')).map((a) => a.href).filter((h) => h.startsWith(location.origin + '/'))` }, sessionId).catch(() => null);
    for (const href of new Set((lk && lk.result && lk.result.value) || [])) {
      const u = new URL(href), key = u.pathname + u.search;
      if (/^\/(v1|mcp)(\/|$)/.test(u.pathname)) continue;
      // a page that stubs /v1/stats sets its own chat state: on a chat-off server its shown /chat/ links are 404s by design
      if (!chatOn && /^\/chat\//.test(u.pathname) && (page.stubs || []).some((st) => /v1\/stats/.test(st.match))) continue;
      if (!linkCache.has(key)) linkCache.set(key, fetch(base + key, { headers: { Accept: 'text/html' } }).then(async (r) => ({ status: r.status, html: r.ok ? await r.text() : '' })).catch(() => ({ status: 0, html: '' })));
      const got = await linkCache.get(key);
      const self = key === new URL(base + page.path).pathname + new URL(base + page.path).search;
      // a not-found page may link to its own address (it is the page being shown): that 404 is the one expected
      if (got.status === 0 || got.status >= 400) { if (!(self && want === 404 && got.status === 404)) res.fail.push(`link to ${key}: HTTP ${got.status}`); continue; }
      const id = decodeURIComponent(u.hash.slice(1));
      if (!id || /[=/:]/.test(id) || /^\/(app|chat|playground)\//.test(u.pathname)) continue;
      const here = u.pathname + u.search === new URL(base + page.path).pathname + new URL(base + page.path).search;
      let found;
      if (here) { const q = await send('Runtime.evaluate', { returnByValue: true, expression: `!!(document.getElementById(${JSON.stringify(id)}) || document.getElementsByName(${JSON.stringify(id)}).length)` }, sessionId).catch(() => null); found = !!(q && q.result && q.result.value); }
      else found = new RegExp(`\\b(id|name)=["']${id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}["']`).test(got.html);
      if (!found) res.fail.push(`link to ${key}#${id}: no such anchor on that page`);
    }
    // every declared stub must have answered at least one request (a stub left behind by a changed URL would let a
    // check pass on live data), and one stub answering different endpoints fails: '/holders\\?' also matched
    // '/fund-holders?' and fed the wrong section (found 6 Dec)
    for (const sl of page.slow || []) { if (!sl.hit) res.fail.push('slow rule never matched a request: ' + sl.match); delete sl.hit; }
    (page.stubs || []).forEach((st, i) => {
      const hit = stubHits.get(i);
      // a sentinel ("never": true) proves a request is NOT made: it fails when hit, and is never required to be
      if (st.never) { if (hit) res.fail.push('a request the page must not make was made: ' + st.match); return; }
      if (!hit) res.fail.push('stub never matched a request: ' + st.match);
      // a stub meant for a family of endpoints says so: "multi": true with a "reason" (PM, 6 Dec); otherwise it is a FAIL
      else if (hit.size > 1 && !(st.multi && st.reason)) res.fail.push('stub ' + st.match + ' answered ' + hit.size + ' endpoints (anchor it, or mark it "multi" with a reason): ' + [...hit].join(', '));
    });
    // sweepAt (brand B-4): open the first figure's provenance card, hold every animation at that many ms, and
    // read the figure's pixels: in the columns the marker already covers, no pixel may be light text (blue > 150)
    if (page.sweepAt != null) {
      const r2 = await send('Runtime.evaluate', { returnByValue: true, expression: `(() => { const d = document.querySelector('${page.sweepDoor || '#pane-overview .ov-table .door'}'); if (!d) return null;
        d.scrollIntoView({ block: 'center' }); d.click(); document.getAnimations().forEach((a) => { a.pause(); a.currentTime = ${+page.sweepAt}; });
        const r = d.getBoundingClientRect(); return { x: r.left + scrollX, y: r.top + scrollY, width: r.width, height: r.height, scale: 2 }; })()` }, sessionId);
      const clip = r2.result && r2.result.value;
      if (!clip) res.fail.push('sweep: no figure door to open');
      else {
        // let the held frame paint before the capture (two animation frames)
        await send('Runtime.evaluate', { awaitPromise: true, expression: 'new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(1))))' }, sessionId);
        await sleep(120);
        const shot = await send('Page.captureScreenshot', { format: 'png', clip }, sessionId);
        const im = decodePng(Buffer.from(shot.data, 'base64')), yellow = (c) => c[0] > 200 && c[1] > 180 && c[2] < 130;
        let cols = 0, light = 0;
        for (let x = 8; x < im.w - 2; x++) { // from x = 8: the highlight's rounded corners show the page through
          const half = (cx) => { let n = 0; for (let y = 0; y < im.h; y++) if (yellow(im.at(cx, y))) n++; return n >= im.h * 0.5; };
          if (!half(x) || !half(x + 2)) continue; // a covered column away from the clip's moving edge
          cols++; for (let y = 0; y < im.h; y++) if (im.at(x, y)[2] > 150) light++;
        }
        if (cols < 5) res.fail.push(`sweep at ${page.sweepAt} ms: the marker covers ${cols} columns, too few to judge`);
        else if (light) res.fail.push(`sweep at ${page.sweepAt} ms: ${light} light pixels under the marker (the figure must be ink wherever the marker is)`);
      }
    }
    // a live (unstubbed) view that failed: what each API call answered (URL, status, item count, the first 500 bytes),
    // so a flake is explained, not guessed. Never on a keyed view or an account endpoint (no part of a key in a log)
    if (res.fail.length && !page.stubs && !keyed) {
      res.api = [];
      for (const a of api.slice(0, 12)) {
        const url = a.url.replace(/^https?:\/\/[^/]+/, '').replace(/([?&](?:key|api_key|token)=)[^&]*/gi, '$1…');
        if (/\/v1\/(developer|account|keys?)\b/.test(url)) { res.api.push(`${a.status} ${url} (account endpoint: body not logged)`); continue; }
        const got = await send('Network.getResponseBody', { requestId: a.id }, sessionId).catch(() => null);
        const body = got ? (got.base64Encoded ? Buffer.from(got.body, 'base64').toString() : got.body) : '';
        let n = '?'; try { const j = JSON.parse(body); const l = Array.isArray(j) ? j : ['data', 'items', 'events', 'nodes', 'results'].map((k) => j[k]).find(Array.isArray); if (l) n = l.length; } catch {}
        res.api.push(`${a.status} ${url} items=${n} ${JSON.stringify(body.slice(0, 500))}`);
      }
      if (api.length > 12) res.api.push(`… and ${api.length - 12} more`);
      for (const q of sent.values()) res.api.push(`pending ${Date.now() - q.t} ms, no answer yet: ${q.url.replace(/^https?:\/\/[^/]+/, '').replace(/([?&](?:key|api_key|token)=)[^&]*/gi, '$1…')}`);
    }
    if (out && !keyed) {
      mkdirSync(out, { recursive: true });
      const shot = await send('Page.captureScreenshot', { format: 'jpeg', quality: 70 }, sessionId);
      const slug = (page.path.replace(/[^a-z0-9]+/gi, '-').replace(/^-|-$/g, '') || 'home') + (theme ? '-' + theme : '') + '-' + width;
      writeFileSync(join(out, slug + '.jpg'), Buffer.from(shot.data, 'base64'));
    }
    await send('Target.closeTarget', { targetId });
    await send('Target.disposeBrowserContext', { browserContextId }).catch(() => {});
  // this view's API requests that reached the server, for the totals and the pace
  const real = mine.filter((m) => !stubbed.has(m.id)), per = {};
  for (const m of real) { apiLog.push({ t: m.t, cls: m.cls }); per[m.cls] = (per[m.cls] || 0) + 1; }
  for (const c in per) viewNeed[c] = Math.max(viewNeed[c] || 0, per[c]);
  return res;
}
// a PNG from Page.captureScreenshot (8-bit RGB or RGBA, not interlaced), for the sweep check
function decodePng(b) {
  let p = 8, w = 0, h = 0, ct = 2; const idat = [];
  while (p < b.length) {
    const len = b.readUInt32BE(p), type = b.toString('ascii', p + 4, p + 8), d = b.subarray(p + 8, p + 8 + len);
    if (type === 'IHDR') { w = d.readUInt32BE(0); h = d.readUInt32BE(4); ct = d[9]; } else if (type === 'IDAT') idat.push(d);
    p += 12 + len;
  }
  const bpp = ct === 6 ? 4 : 3, st = w * bpp, raw = inflateSync(Buffer.concat(idat)), px = Buffer.alloc(w * h * bpp);
  for (let y = 0; y < h; y++) {
    const f = raw[y * (st + 1)], row = y * (st + 1) + 1;
    for (let x = 0; x < st; x++) {
      const a = x >= bpp ? px[y * st + x - bpp] : 0, u = y ? px[(y - 1) * st + x] : 0, c = x >= bpp && y ? px[(y - 1) * st + x - bpp] : 0;
      let pr = 0;
      if (f === 1) pr = a; else if (f === 2) pr = u; else if (f === 3) pr = (a + u) >> 1;
      else if (f === 4) { const q = a + u - c, pa = Math.abs(q - a), pb = Math.abs(q - u), pc = Math.abs(q - c); pr = pa <= pb && pa <= pc ? a : pb <= pc ? u : c; }
      px[y * st + x] = (raw[row + x] + pr) & 255;
    }
  }
  return { w, h, at: (x, y) => { const i = (y * w + x) * bpp; return [px[i], px[i + 1], px[i + 2]]; } };
}
// ---- run ----
// the anchors /docs/flags/ offers (its element ids), read once: every link to /docs/flags/#x on any view must name one
// the mapping version the service states, read once: every page must show that one
const statsMapping = await fetch(base + '/v1/stats', { signal: AbortSignal.timeout(15000) }).then((r) => r.json()).then((d) => d.mapping_version || null).catch(() => null);
// each in-site link target, fetched once per run (path and query): its status and HTML
const linkCache = new Map();
const flagIds = await fetch(base + '/docs/flags/', { signal: AbortSignal.timeout(15000) }).then((r) => (r.ok ? r.text() : '')).then((t) => new Set([...t.matchAll(/\bid="([^"]+)"/g)].map((m) => m[1]))).catch(() => new Set());
const results = [];
let failures = 0;
const hasTestKey = (() => { try { return !!readFileSync(join(homedir(), '.config/provenance/ui-test-key'), 'utf8').trim(); } catch { return false; } })();
let skipped = 0;
// chat is off at launch (owner, 11 Dec): a check marked "chat": "on" runs only when /v1/stats says features.chat (or
// has no features: an older server, chat on), one marked "off" only when it says false; skipped and said so otherwise
const chatOn = await fetch(base + '/v1/stats', { signal: AbortSignal.timeout(15000) }).then((r) => r.json()).then((d) => !d.features || !!d.features.chat).catch(() => true);
let chatSkipped = 0, retries = 0;
for (const page of config.pages) {
  if (only && !only.has(page.path)) continue;
  if (page.chat && (page.chat === 'on') !== chatOn) { console.log(`skip ${page.path} (needs chat ${page.chat})`); chatSkipped++; continue; }
  // a check that needs the ui test key is skipped, and said so on every run, when no key is on this machine
  if (page.storage && Object.values(page.storage).includes('@ui-test-key') && !hasTestKey) { console.log(`skip ${page.path} (needs the ui test key)`); skipped++; continue; }
  for (const theme of page.themes || [null]) {
    for (const width of page.widths || widths) {
      // a per-address limit can answer 429 when views run back to back: wait and look again. How long the view
      // took, retries included, and each retry with the path that answered 429, so limit noise never reads as
      // latency (PM, 11 Dec)
      let res, retry = []; const t0 = Date.now();
      let paced = 0;
      for (let attempt = 0; attempt < 3; attempt++) {
        if (Object.keys(RPM).length) paced += await pace();
        // a view that never finishes (a hung page or browser, 23 Dec: an hour lost in a gate) fails with its URL after
        // viewTimeoutMs (default 120 s); never retried. Its tab is closed, and a browser that no longer answers stops the run
        const slot = {}, limit = page.viewTimeoutMs || 120000;
        // a view that throws (a CDP call that timed out: 23 Dec, "timeout Page.enable" ended a run) fails as itself too
        res = await Promise.race([view(page, theme, width, slot).catch((e) => ({ thrown: e })), sleep(limit).then(() => null)]);
        if (res && res.thrown) {
          res = { fail: [`view failed (${(res.thrown && res.thrown.message) || res.thrown}): ${base}${page.path}${theme ? ' [' + theme + ']' : ''} @${width}`], warn: [], api: [] };
          if (slot.targetId) send('Target.closeTarget', { targetId: slot.targetId }).catch(() => {});
          if (slot.browserContextId) send('Target.disposeBrowserContext', { browserContextId: slot.browserContextId }).catch(() => {});
          const ok = await Promise.race([send('Browser.getVersion').then(() => true, () => false), sleep(10000).then(() => false)]);
          if (!ok) { console.log(`FAIL ${page.path} @${width}: ${res.fail[0]}`); console.log('the browser stopped answering: the run stops here (exit 3), not hangs'); process.exit(3); }
          break;
        }
        if (!res) {
          res = { fail: [`view timed out after ${Math.round(limit / 1000)} s without finishing: ${base}${page.path}${theme ? ' [' + theme + ']' : ''} @${width}`], warn: [], api: [] };
          if (slot.targetId) send('Target.closeTarget', { targetId: slot.targetId }).catch(() => {});
          if (slot.browserContextId) send('Target.disposeBrowserContext', { browserContextId: slot.browserContextId }).catch(() => {});
          const alive = await Promise.race([send('Browser.getVersion').then(() => true, () => false), sleep(10000).then(() => false)]);
          if (!alive) { console.log(`FAIL ${page.path} @${width}: ${res.fail[0]}`); console.log('the browser stopped answering: the run stops here (exit 3), not hangs'); process.exit(3); }
          break;
        }
        const hit = res.fail.filter((f) => / 429 /.test(f));
        if (!hit.length || attempt === 2) break;
        retry.push(...hit.map((f) => (f.match(/\[([^\]]+)\]\s*$/) || [])[1] || 'the page'));
        retries++; await sleep(30000);
      }
      const ms = Date.now() - t0;
      failures += res.fail.length;
      results.push({ path: page.path, theme, width, ms, ...res });
      if (!flag('json')) {
        const label = `${page.path}${theme ? ' [' + theme + ']' : ''} @${width}`;
        console.log(`${res.fail.length ? 'FAIL' : 'ok  '} ${label} (${(ms / 1000).toFixed(1)} s${paced ? ', ' + Math.round(paced / 1000) + ' s of it paced' : ''}${retry.length ? ', retried after a 429 on ' + [...new Set(retry)].join(', ') : ''})`);
        for (const f of res.fail) console.log('     ✗ ' + f);
        for (const w of res.warn) console.log('     · ' + w);
        for (const i of res.info || []) console.log('     i ' + i);
        for (const a of res.api || []) console.log('     ⇢ ' + a);
      }
    }
  }
}
if (flag('json')) console.log(JSON.stringify(results, null, 2));
// the API requests the pages sent that reached the server, by class: the total and the busiest 60 s (sliding)
if (!flag('json') && apiLog.length) {
  const peak = (c) => { const ts = apiLog.filter((a) => a.cls === c).map((a) => a.t); let m = 0; for (let i = 0, j = 0; i < ts.length; i++) { while (ts[i] - ts[j] >= 60000) j++; m = Math.max(m, i - j + 1); } return m; };
  console.log('\nAPI requests that reached the server: ' + ['public', 'stats', 'demo', 'keyed', 'other'].filter((c) => apiLog.some((a) => a.cls === c)).map((c) => `${c} ${apiLog.filter((a) => a.cls === c).length} (busiest minute ${peak(c)})`).join(', ') + (Object.keys(RPM).length ? '; paced to ' + Object.entries(RPM).map(([c, b]) => c + ' ' + b + '/min').join(', ') : '') + '.');
}
// the slowest views, above the totals (the gate reads the last line)
else if (results.length > 1) console.log('\nslowest views:\n  ' + results.slice().sort((a, b) => b.ms - a.ms).slice(0, 10).map((r) => `${r.path}${r.theme ? ' [' + r.theme + ']' : ''} @${r.width} ${(r.ms / 1000).toFixed(1)} s`).join('\n  '));
if (!flag('json')) console.log(`\n${results.length} page views, ${failures} failure(s).` + (skipped ? ` ${skipped} skipped for want of the ui test key.` : '') + (chatSkipped ? ` ${chatSkipped} skipped: chat is ${chatOn ? 'on' : 'off'} on this server.` : '') + ` 429 retries: ${retries}.`);
ws.close(); cleanup();
process.exit(failures ? 1 : 0);
