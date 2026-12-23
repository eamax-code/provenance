/* The knowledge graph (G-2; docs/contracts/graph.md, G-1). Companies, people, funds, securities, places,
   nonprofits and organisations as one graph as of a date, every connection cited to its sec.gov/Archives filing.
   This file is the page: the state in the URL, the API calls, the panel, the list view, the time strip and the
   searches. The drawing is a renderer loaded on demand: the 3D one (fg3d.js) where WebGL works and motion is welcome,
   else, or once its context is lost, the SVG one (svg.js, laid out by layout.worker.js). Both draw the same scene,
   and the list view is the same data as a table, so nothing is only in the picture. Text goes in by textContent. */
import { KINDS, FAMILY, RINGS, rings, shapeSvg, SHAPE_D, scene as sceneOf } from '/graph/model.js';
export { KINDS, FAMILY, RINGS, rings, shapeSvg, SHAPE_D };
const $ = (id) => document.getElementById(id);
const el = (tag, attrs, kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) { if (v == null || v === false) continue; if (k === 'text') n.textContent = v; else if (k === 'on') for (const [e, f] of Object.entries(v)) n.addEventListener(e, f); else n.setAttribute(k, v); }
  for (const c of kids || []) if (c != null && c !== '') n.append(c);
  return n;
};
const ARCHIVE = /^https:\/\/www\.sec\.gov\/Archives\//;
const fill = (n, kids) => n.replaceChildren(...kids.filter((k) => k != null && k !== false && k !== ''));
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const day = (iso) => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ''); return m ? +m[3] + ' ' + MON[+m[2] - 1] + ' ' + m[1] : ''; };
const key = () => { try { return localStorage.getItem('prv_api_key'); } catch (e) { return null; } };
const reduce = matchMedia('(prefers-reduced-motion: reduce)');

// the relation in words, read from source to target
const REL = {
  officer_of: 'officer of', director_of: 'director of', ten_pct_owner_of: '10% owner of', holds: 'holds (13F)',
  fund_holds: 'holds (N-PORT)', subsidiary_of: 'subsidiary of', activist_stake: 'stake in (13D/G)', issues: 'issues',
  listed_on: 'listed on', located_in: 'located in', same_ein: 'same EIN as', operates_in: 'operates in'
};
// the same relation read from the target's side, for the panel of the node a connection points at
const INV = {
  officer_of: 'officer', director_of: 'director', ten_pct_owner_of: '10% owner', holds: 'held by (13F)', fund_holds: 'held by (N-PORT)',
  subsidiary_of: 'subsidiary', activist_stake: 'stake held by (13D/G)', issues: 'issued by', listed_on: 'lists', located_in: 'location of', same_ein: 'same EIN as', operates_in: 'venue'
};
/* ---- state, in the URL ---- */
const Q = new URLSearchParams(location.search);
const S = {
  // a 12(b) class id runs to 86 characters
  node: /^[a-z]+:[\w:.-]{1,100}$/.test(Q.get('node') || '') ? Q.get('node') : 'company:0000320193',
  depth: Q.get('depth') === '2' ? 2 : 1,
  as_of: /^\d{4}-\d{2}-\d{2}$/.test(Q.get('as_of') || '') ? Q.get('as_of') : null,
  kinds: new Set((Q.get('kinds') || Object.keys(KINDS).join(',')).split(',').filter((k) => KINDS[k])),
  view: Q.get('view') === 'list' ? 'list' : 'graph',
  sel: Q.get('sel') || null,
  to: Q.get('to') || null,
  renderer: Q.get('renderer'), // "svg" forces the 2D fallback (a check, or a reader who wants it)
  open: RINGS[Q.get('open')] ? Q.get('open') : null, // the family fanned out (one at a time)
  full: new Set() // families shown whole
};
function syncUrl() {
  const u = new URLSearchParams();
  u.set('node', S.node);
  if (S.depth === 2) u.set('depth', '2');
  if (S.as_of) u.set('as_of', S.as_of);
  if (S.kinds.size !== Object.keys(KINDS).length) u.set('kinds', [...S.kinds].join(','));
  if (S.view === 'list') u.set('view', 'list');
  if (S.sel && S.sel !== S.node) u.set('sel', S.sel);
  if (S.to) u.set('to', S.to);
  if (S.open) u.set('open', S.open);
  if (S.renderer) u.set('renderer', S.renderer);
  try { history.replaceState(null, '', location.pathname + '?' + u.toString()); } catch (e) {}
}

/* ---- the API: keyed with a key (depth 2, paths, the typeahead), else the public twin (depth 1, showcase) ---- */
async function api(path) {
  const k = key();
  const r = await fetch(path, { headers: Object.assign({ Accept: 'application/json' }, k ? { 'X-API-Key': k } : {}) }).catch(() => null);
  if (!r) return { ok: false, status: 0, b: {} };
  return { ok: r.ok, status: r.status, b: await r.json().catch(() => ({})) };
}
// one step out, the graph loads its whole history once (G-1b) and the time strip filters it here, with no request per
// date; two steps out (a key) still asks the API for each date
const histMode = () => S.depth === 1 || !key();
const today = () => new Date().toISOString().slice(0, 10);
const asOf = () => S.as_of || today();
// the contract's rule: in force on d when from <= d (or from is null) and (to is null or d < to)
const spanAt = (e, d) => (e.spans || []).find((s) => (s.from == null || s.from <= d) && (s.to == null || d < s.to));
const inForce = (e, d) => !e.spans || !!spanAt(e, d);
// a role ended by the two-year rule: to = the last filing on it + two years + a day, so that filing's date is exact
const lastFiled = (s) => { const t = new Date(s.to + 'T00:00:00Z'); t.setUTCDate(t.getUTCDate() - 1); t.setUTCFullYear(t.getUTCFullYear() - 2); return t.toISOString().slice(0, 10); };
// a role drawn unconfirmed (dashed, faint, said in words): past its last filing nothing on file says it went on, or
// the owner's latest Form 3/4/5 does not tick its box (a fact about that filing, never an end; as of the date shown)
function unconfirmed(e, d) {
  const s = spanAt(hist(e) || e, d), a = e.attrs || {};
  if (s && s.to && s.to_basis === 'two_years_without_filing' && d > lastFiled(s)) return { last: lastFiled(s) };
  if (a.box_on_latest_filing === false && a.latest_filing && (!e.spans || !S.as_of)) return { latest: a.latest_filing }; // a history's flag is today's
  return null;
}
function neighbourhood(node, depth) {
  const p = new URLSearchParams({ node });
  if (histMode()) p.set('history', 'true'); else if (S.as_of) p.set('as_of', S.as_of);
  if (key()) { p.set('depth', String(depth)); p.set('limit', '150'); if (S.kinds.size !== Object.keys(KINDS).length) p.set('kinds', [...S.kinds].join(',')); return api('/v1/graph/neighborhood?' + p); }
  return api('/v1/public/graph/neighborhood?' + p);
}

/* ---- the graph held on the page: the centre's neighbourhood plus whatever was expanded ---- */
const G = { nodes: new Map(), edges: new Map(), meta: null, expanded: new Set(), route: null, at: new Map() };
function merge(b, replace) {
  if (replace) { G.nodes.clear(); G.edges.clear(); G.expanded.clear(); }
  for (const n of b.nodes || []) G.nodes.set(n.id, Object.assign({}, G.nodes.get(n.id), n));
  for (const e of b.edges || []) G.edges.set(e.id, e);
  // edge_count is per response; on a merged page it is recounted here, still a count of what is shown
  const c = new Map(); for (const e of G.edges.values()) for (const id of [e.source, e.target]) c.set(id, (c.get(id) || 0) + 1);
  for (const n of G.nodes.values()) n.shown_edges = c.get(n.id) || 0;
}
// what the response holds, as the kinds filter leaves it: the list view and the panel use all of it
// a capped history may lack what was in force on a date, today included (PM): then the API's answer for that date
// (as_of; the plain response today) is what is drawn and listed, asked once per date; the history only drives the bars
const capped = () => !!(G.meta && G.meta.history && G.meta.truncated);
let atT = 0;
async function atDate(d) {
  if (G.at.has(d)) return; G.at.set(d, null);
  const r = await api((key() ? '/v1/graph/neighborhood?' : '/v1/public/graph/neighborhood?') + new URLSearchParams(d ? { node: S.node, as_of: d } : { node: S.node }));
  if (!r.ok) { G.at.delete(d); return; }
  G.at.set(d, r.b); for (const n of r.b.nodes || []) if (!G.nodes.has(n.id)) G.nodes.set(n.id, n);
  if ((S.as_of || '') === d) draw();
}
// with a history, what was in force on the strip's date: a node shows while one of its connections does (the centre always)
function data() {
  const d = asOf(), b = capped() && G.at.get(S.as_of || ''), hist = !b && !!(G.meta && G.meta.history), now = (b ? b.edges : [...G.edges.values()]).filter((e) => !hist || inForce(e, d)), on = new Set([S.node]);
  for (const e of now) on.add(e.source), on.add(e.target);
  const ns = (b ? b.nodes.map((n) => G.nodes.get(n.id) || n) : [...G.nodes.values()]).filter((n) => (S.kinds.has(n.kind) || n.id === S.node) && (!hist || on.has(n.id))), ids = new Set(ns.map((n) => n.id));
  const es = now.filter((e) => ids.has(e.source) && ids.has(e.target));
  for (const e of es) e.unconfirmed = unconfirmed(e, d);
  if (hist || b) { const c = new Map(); for (const e of es) for (const id of [e.source, e.target]) c.set(id, (c.get(id) || 0) + 1); for (const n of ns) n.shown_edges = c.get(n.id) || 0; }
  return { nodes: ns, edges: es };
}
const RING_CAP = 20, FANS = !matchMedia('(max-width: 860px)').matches;
function scene() {
  const sc = sceneOf(data(), { center: S.node, open: S.open, full: S.full, fans: FANS, sel: S.sel, route: G.route, expanded: G.expanded, cap: RING_CAP });
  S.open = sc.open; G.ringTotals = sc.totals; G.fam = sc.fam;
  return sc;
}
function showAll(f) { S.full.add(f); draw(); }
// open a family, or fold it; the panel opens its section, and on a phone the sheet rises to show it
function toggleFamily(f) {
  S.open = S.open === f ? null : f; syncUrl(); draw();
  if (S.open) raise(f);
}
// on a phone the sheet rises to the family's section, for a tap and for a shared link with ?open= alike
let raised = false;
function raise(f) {
  if (FANS) return false;
  const p = $('gx-panel'), s = p.querySelector('details.gx-fsec[data-fam="' + f + '"]'); if (!s) return false;
  p.dataset.sheet = 'half'; const b = p.querySelector('.gx-handle'); if (b) { b.setAttribute('aria-expanded', 'true'); b.setAttribute('aria-label', SHEET_NAME.half); }
  s.scrollIntoView({ block: 'nearest' }); return (raised = true);
}

/* ---- the renderer, loaded on demand ---- */
let R = null, worker = null, pos = {};
// + / − / Fit for both renderers: zoom without a pinch or a wheel, by touch, mouse or keyboard (PM, 18 Dec)
$('gx-zoom').addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b || !R) return; if (b.dataset.z === 'fit') { if (R.refit) R.refit(); } else if (R.zoom) R.zoom(b.dataset.z === 'in' ? 0.8 : 1.25); });
function webgl() { try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2') || c.getContext('webgl')); } catch (e) { return false; } }
// 3D only with WebGL and without reduced motion (or ?renderer=3d); any failure to load or start it, and a lost context
// later, falls back to the SVG view
let lost = false, sizeNote = '', mounting = null;
// one renderer at a time (QA F-053, 23 Dec): a second company asked for while the 3D files still download waits for the
// same mount, never starts another; and any old renderer is taken down before a new one mounts
function renderer() {
  if (R) return Promise.resolve(R);
  return mounting || (mounting = mountRenderer().finally(() => { mounting = null; }));
}
async function mountRenderer() {
  const o = { kinds: KINDS, reduce: reduce.matches, onPick: select, onHoverEdge: edgeTip, onShowAll: showAll, onFamily: toggleFamily, labels: $('gx-labels'), onLost: () => { lost = true; if (R && R.destroy) R.destroy(); R = null; renderer().then(draw); } };
  let gl = !lost && S.renderer !== 'svg' && webgl() && (S.renderer === '3d' || !reduce.matches), mod = gl && await import('/graph/fg3d.js').catch(() => null);
  if (R && R.destroy) R.destroy(); R = null;
  try { R = mod ? mod.mount($('gx-canvas'), o) : null; } catch (e) { R = null; }
  if (!R) { gl = false; mod = await import('/graph/svg.js'); R = mod.mount($('gx-canvas'), o); }
  sizeNote = mod.sizeNote || '';
  document.body.dataset.renderer = gl ? 'webgl' : 'svg'; document.body.dataset.motion = reduce.matches ? 'still' : 'move';
  return R;
}
function layout(sc) {
  if (R && R.own) return;
  if (!worker) { worker = new Worker('/graph/layout.worker.js'); worker.onmessage = (m) => { pos = m.data.pos; if (R) R.positions(pos, m.data.done, m.data.sectors); }; }
  worker.postMessage({ center: S.node, open: FANS ? S.open : null, nodes: sc.aggs.map((a) => ({ id: a.id, agg: true, fam: a.fam, label: a.label }))
    .concat(sc.nodes.filter((n) => n.id !== S.node).map((n) => ({ id: n.id, label: n.label, fam: (sc.rg[n.id] || {}).ring, parent: (sc.rg[n.id] || {}).parent, order: sc.order[n.id] == null ? 999 : sc.order[n.id] }))) });
}
function draw() {
  const sc = scene();
  if (R) { R.set(sc.nodes, sc.edges, pos, { center: S.node, totals: G.ringTotals, aggs: sc.aggs, open: FANS ? S.open : null, rg: sc.rg, top: sc.top, all: (() => { const v = data(); return { nodes: v.nodes.length, edges: v.edges.length }; })() }); R.select(S.sel || S.node); R.route(G.route); }
  layout(sc); panel(); list(); legend(); histStrip();
  if (capped() && !G.at.has(S.as_of || '')) { clearTimeout(atT); const d = S.as_of || ''; atT = setTimeout(() => atDate(d), G.at.size ? 250 : 0); }
  if (!raised && S.open && S.node && (!S.sel || S.sel === S.node)) raise(S.open); // a link with ?open= on a phone, once its panel is there
}

/* ---- loading ---- */
let seq = 0;
async function load(replace) {
  const my = ++seq; status('Loading the graph…');
  const r = await neighbourhood(S.node, key() ? S.depth : 1);
  if (my !== seq) return;
  if (!r.ok) {
    const e = (r.b && r.b.error) || {};
    // keyless, the API answers 404 for any node that is not a showcase company ("Only the showcase companies are
    // public"): that node exists, so say what a free key opens, never that nothing has that id (17 Dec)
    const keyless = !key() && (r.status === 403 || (r.status === 404 && /showcase/i.test(e.message || '')));
    const msg = keyless ? 'Without a key the graph covers the showcase companies, one step out. A free key opens any company, person, fund, security, venue or nonprofit, two steps out and paths.' : r.status === 404 ? 'Nothing with that id is in the data.' : r.status === 403 ? (e.message || 'This key cannot open that graph.') : r.status === 422 ? (e.message || 'That is not a node id.') : r.status === 429 ? 'Too many requests this minute. Try again in a moment.' : 'The graph could not load. Check the connection and try again.';
    status(msg);
    // nothing drawn yet (a first load): the panel says so too, instead of "Loading…", and keyless it offers two ways
    // on, a showcase graph and a free key (launch pass, PM 18 Dec)
    if (!G.nodes.size) fill($('gx-panel'), [el('h2', { id: 'gx-panel-h', text: keyless ? 'This needs a free key' : 'Nothing to show' }), el('p', { class: 'gx-facts', text: msg }),
      keyless ? el('p', { class: 'gx-acts' }, [el('a', { class: 'btn small', href: '/graph/?node=company:0000320193', text: 'Open Apple’s graph' }), el('a', { class: 'btn small', href: '/account/', text: 'Get a free key' })]) : null]);
    return;
  }
  G.meta = r.b; G.route = null; merge(r.b, replace); G.cov = r.b.history ? r.b.coverage || {} : null; if (replace) G.at.clear(); setRange(rangeStart());
  if (!G.nodes.has(S.sel)) S.sel = S.node;
  status(''); syncUrl();
  await renderer(); draw();
  if (S.to) path();
}
async function expand(id) {
  if (G.expanded.has(id)) return;
  if (R) R.busy(id, true);
  const r = await neighbourhood(id, 1);
  if (R) R.busy(id, false);
  if (!r.ok) { status(r.status === 403 && !key() ? 'Opening the graph past the showcase companies needs a free key.' : 'That node could not be expanded right now.'); return; }
  G.expanded.add(id); merge(r.b); if (R && R.refit) R.refit(); draw();
}
function status(t) { const s = $('gx-status'); s.textContent = t; s.hidden = !t; }

/* ---- the panel: the selected node's facts as filed, and every connection shown with its filing ---- */
// on a phone the panel is a bottom sheet: a handle steps it from a peek to half the screen to nearly all of it
const SHEET = ['peek', 'half', 'full'], SHEET_NAME = { peek: 'Show more of the panel', half: 'Show the whole panel', full: 'Show less of the panel' };
function handle() {
  const p = $('gx-panel'), st = p.dataset.sheet || 'peek';
  return el('button', { type: 'button', class: 'gx-handle', 'aria-label': SHEET_NAME[st], 'aria-expanded': String(st !== 'peek'), on: { click: () => {
    const nx = SHEET[(SHEET.indexOf(p.dataset.sheet || 'peek') + 1) % SHEET.length]; p.dataset.sheet = nx;
    const b = p.querySelector('.gx-handle'); b.setAttribute('aria-label', SHEET_NAME[nx]); b.setAttribute('aria-expanded', String(nx !== 'peek'));
  } } });
}
function nodeHref(n) {
  const k = n.id.split(':');
  if (n.kind === 'company') return '/companies/' + parseInt(k[1], 10);
  if (n.kind === 'nonprofit') return '/nonprofits/org/?id=' + encodeURIComponent(k[1] + ':' + k[2]);
  if (n.kind === 'fund' && /^\d+$/.test(k[1]) && (n.attrs || {}).fund_kind === 'manager') return '/managers/' + parseInt(k[1], 10) + '/';
  return null;
}
function idLine(n) {
  const k = n.id.split(':');
  return { company: 'CIK ' + k[1], person: 'CIK ' + k[1], fund: /^S\d+/.test(k[1]) ? 'Series ' + k[1] : 'CIK ' + k[1], security: k[2] === 'cls' ? '12(b) class · CIK ' + k[1] : k.length > 2 ? 'Class named in a Form 25' : 'ISIN ' + k[1],
    venue: 'MIC ' + k[1], place: k[1], nonprofit: (k[1] === 'us' ? 'EIN ' : 'BN ') + k[2], org: k.length > 2 ? 'Listed in an Exhibit 21' : 'CIK ' + k[1] }[n.kind] || n.id;
}
function cite(c) {
  if (!c) return '—';
  // no filing (MIC register, FIRDS): text, no link
  if (!c.form && !c.filed_date && c.other) return /firds\.esma\.europa\.eu/.test(c.other) ? 'ESMA FIRDS register' : c.other;
  const t = formName(c.form) + ', filed ' + day(c.filed_date);
  return ARCHIVE.test(c.url || '') ? el('a', { href: c.url, target: '_blank', rel: 'noopener', text: t + ' ↗' }) : t;
}
// a bare form number reads as a form: "Form 4", "Form 25-NSE"; named forms (10-K, 13F-HR, SCHEDULE 13G) as filed
export function formName(f) { return !f ? 'Filing' : /^\d/.test(f) ? 'Form ' + f : f; }
// an answer drawn from the plain or as_of response takes its span from the history when that holds the same edge
const hist = (e) => e.spans ? e : G.meta && G.meta.history && (G.edges.get(e.id) || {}).spans ? G.edges.get(e.id) : null;
function span(e, sp) {
  const h = hist(e), s = sp || (h && spanAt(h, asOf()));
  if (!s) return e.since || e.until ? (e.since ? day(e.since) : 'not stated') + ' – ' + (e.until ? day(e.until) : 'in force') : e.point_in_time === false ? 'current address' : '—';
  if (s.from == null && s.to == null) return e.point_in_time === false ? 'current address' : 'from a date not stated';
  return fromText(s) + (!s.to ? ', in force' : later(s) ? ', in force · Later filings: ' + endWords(s) : (/^to /.test(endWords(s)) ? ' ' : ', ') + endWords(s));
}
const fromText = (s) => s.from ? (s.from_basis === 'first_loaded' ? 'from at least ' + day(s.from) + ' (no filing we hold shows its start)' : 'from ' + day(s.from)) : 'from a date not stated';
// the Section 16 box (G-1d) says the status had ended by that filing, not when: "ended by <date> (Form 4 box)"
const boxEnd = (s) => s && s.to && s.to_basis === 'no_longer_subject' ? 'ended by ' + day(s.to) + ' (' + formName((s.citation_to || {}).form) + ' box)' : '';
// how a span ended, in words; an end filed after it happened (ended_on, G-1d part 2) is "ended <date> (filed <date>)"
const endWords = (s) => boxEnd(s) || (s.ended_on && s.ended_on < s.to ? 'ended ' + day(s.ended_on) + ' (filed ' + day(s.to) + ')' : 'to ' + day(s.to));
// at a past date a span in force ends after it: its end (and a reopening) is what later filings show, not what was on
// file that day, and is marked so (PM, 11 Dec). An end filed in advance was on file; a rule's end still ahead is not one
const known = (s) => (s.citation_to && s.citation_to.filed_date) || s.to;
const later = (s) => !!(s && s.to && asOf() < known(s) && known(s) <= today());
// the filing whose Section 16 box ended the role in force at the date, for the list's Filing column
const boxCite = (e) => { const h = hist(e), s = h && spanAt(h, asOf()); return boxEnd(s) ? [later(s) ? ' · Later filings: box ' : ' · box: ', cite(s.citation_to)] : []; };
// how a role is unconfirmed, in words: nothing filed on it since its last filing, or its box not ticked on the latest
const uncText = (u) => u.last ? 'unconfirmed: nothing on file since ' + day(u.last) : 'not ticked on the latest ' + formName(u.latest.form) + ', filed ' + day(u.latest.filed_date);
// under a connection: its span and the filing that first showed it, what else was on file that day, then (marked)
// what later filings show: the filing, box or rule that ended it, and a reopening
const MAYTRADE = 'The class may still trade, for example over the counter.';
const coverOff = (e) => e.kind === 'listed_on' ? 'the covers stopped naming this listing' : 'left the 12(b) cover';
const COVER_END = new Set(['not_on_two_covers', 'fifteen_months_without_report']);
function spanLine(e, sp) {
  const h = hist(e), s = sp || (h && spanAt(h, asOf())), u = sp ? null : e.unconfirmed, lat = later(s);
  const out = span(e, sp) === '—' ? [cite(e.citation)] : [lat ? fromText(s) + ', in force' : span(e, sp), ' · ', cite(s ? s.citation_from || e.citation : e.citation)];
  const prev = s && s.from && h.spans.filter((x) => x.to && x.to <= s.from).pop();
  if (prev && boxEnd(prev)) out.push(' · an earlier span ' + boxEnd(prev));
  if (u) out.push(...(u.latest ? [' · not ticked on the latest ', cite(u.latest)] : [' · ' + uncText(u)]));
  const more = h ? h.spans.length - 1 : 0; if (more > 0) out.push(' · ' + more + ' other span' + (more === 1 ? '' : 's') + ' on file');
  const end = [];
  if (s && s.to && s.to_basis === 'filing') end.push(lat ? endWords(s) + ': ' : 'ended: ', cite(s.citation_to));
  else if (boxEnd(s)) end.push((lat ? boxEnd(s) + ': ' : '') + '"no longer subject to Section 16" ticked on ', cite(s.citation_to));
  else if (s && s.to && s.to_basis === 'two_years_without_filing') end.push('last filing on the role ' + day(lastFiled(s)) + '; no filing on file ended it (8-K departures do not end a role), so taken as ended ' + day(s.to) + ', two years on');
  else if (s && s.to && s.to_basis === 'not_on_two_covers') end.push(coverOff(e) + ': last on the cover filed ' + day(s.last_listed) + ', and the next two covers omit it (the second: ', cite(s.citation_to), '). ' + MAYTRADE);
  else if (s && s.to && s.to_basis === 'fifteen_months_without_report') end.push(coverOff(e) + ': the issuer filed no 10-K or 10-Q for 15 months, so taken as ended ' + day(s.to) + (s.last_listed ? '; last on the cover filed ' + day(s.last_listed) : '') + '. ' + MAYTRADE);
  else if (s && s.to && s.to_basis === 'not_reported') end.push('then no report on file for the next quarter by its deadline: a gap, not an exit');
  // a role ended and a later filing shows again: the gap between the two spans, said plainly
  const next = s && s.to && h.spans.find((x) => x.from && x.from >= s.to);
  if (next) end.push(...(end.length ? [' · '] : []), 'on file again from ' + day(next.from));
  if (end.length) out.push(lat || (next && asOf() < next.from) ? ' · Later filings: ' : ' · ', ...end);
  return out;
}
function listingText(e, sp) {
  const a = e.attrs || {}, h = hist(e), s = sp || (h && spanAt(h, asOf())), ex = (s && s.exchange) || a.exchange, sym = (s && s.symbol) || a.symbol;
  if (!ex && !sym) return '';
  const was = h ? [...new Set(h.spans.filter((x) => x !== s && x.exchange && x.exchange !== ex && (!s || !s.from || !x.from || x.from < s.from)).map((x) => x.exchange))] : [];
  return [ex, a.mic ? (ex ? '(' + a.mic + ')' : a.mic) : null].filter(Boolean).join(' ') + (sym ? ' · ' + sym : '') + (was.length ? ' (earlier on its covers: ' + was.join(', ') + ')' : '');
}
// Exhibit 21 (PM, 17 Dec): the caveat, word for word; a row read back (read_corrected) says so
const EX21_CAVEAT = 'Subsidiary lists are read from each filer\u2019s Exhibit 21 as formatted. In a random sample about 3% of rows were misread, most of them in a few lists. Each list links its exhibit.';
const COL_NOTE = 'columns swapped back', COL_WHY = 'The exhibit had its name and place in each other\u2019s columns; shown the right way round.';
const colFixed = (e, other) => (e.attrs || {}).read_corrected === 'column_order' || ((other || {}).attrs || {}).read_corrected === 'column_order';
function edgeRow(e, from, sp) {
  const out = e.source === from, other = G.nodes.get(out ? e.target : e.source) || { label: out ? e.target : e.source };
  const rel = out ? REL[e.kind] || e.kind : INV[e.kind] || e.kind;
  const a = e.attrs || {}, extra = e.kind === 'listed_on' ? (out ? listingText(e, sp) : '') :  (e.kind === 'issues' && a.symbol ? a.symbol : '') || a.title || (a.percent != null ? a.percent + '%' : '') || (a.value_usd != null ? '$' + Math.round(a.value_usd).toLocaleString('en-US') + ' as filed' + (a.quarter ? ', ' + a.quarter : '') : '') || a.jurisdiction || a.mic || '';
  return el('li', { 'data-edge': e.id }, [el('span', { class: 'gx-rel', text: rel + (extra && extra.toLowerCase() !== rel.toLowerCase() ? ' · ' + extra : '') }), el('button', { type: 'button', class: 'linkish', text: other.label, on: { click: () => select(other.id, true) } }),
    colFixed(e, other) ? el('span', { class: 'tag gx-colfix', title: COL_WHY, text: COL_NOTE }) : null,
    el('span', { class: 'gx-sub' }, spanLine(e, sp))]);
}
// a renamed 12(b) class (BLL to BALL): its symbols as the covers tagged them
function symbolsLine(n) {
  const ss = n.kind === 'security' && Array.isArray((n.attrs || {}).symbols) ? n.attrs.symbols.filter((x) => x && x.symbol) : [];
  if (ss.length < 2) return null;
  // still issued: its last symbol runs on (PM, 14 Dec)
  const live = [...G.edges.values()].some((e) => e.kind === 'issues' && e.target === n.id && (e.spans ? e.spans.some((x) => !x.to) : !e.until));
  const run = (x, last) => !x.from ? '' : last && live ? ' since ' + day(x.from) + (x.to && x.to !== x.from ? ' (latest cover ' + day(x.to) + ')' : '') : ' ' + day(x.from) + (x.to && x.to !== x.from ? ' – ' + day(x.to) : '');
  return el('p', { class: 'gx-facts gx-symbols', text: 'Symbols on its covers: ' + ss.map((x, i) => x.symbol + run(x, i === ss.length - 1)).join(', then ') });
}
// connections that ended by the date shown, each with its last span (PM, 14 Dec)
function endedBefore(n) {
  if (!(G.meta && G.meta.history)) return [];
  const d = asOf(), out = [];
  for (const e of G.edges.values()) {
    if ((e.source !== n.id && e.target !== n.id) || !e.spans || inForce(e, d)) continue;
    const o = G.nodes.get(e.source === n.id ? e.target : e.source); if (!o || !S.kinds.has(o.kind)) continue;
    const s = e.spans.filter((x) => x.to && x.to <= d).sort((a, b) => a.to.localeCompare(b.to)).pop(); if (s) out.push([e, s]);
  }
  return out.sort((a, b) => b[1].to.localeCompare(a[1].to));
}
function endedSection(n) {
  const ended = endedBefore(n); if (!ended.length) return null;
  const ul = el('ul', { class: 'gx-conn', 'aria-label': 'Connections of ' + n.label + ' that ended before ' + (S.as_of ? day(S.as_of) : 'today') + ', each with its filing' });
  // built when first opened: a company's ended roles can run to hundreds
  const d = el('details', { class: 'gx-fsec gx-ended', on: { toggle: () => { if (d.open && !ul.childElementCount) fill(ul, ended.map(([e, s]) => edgeRow(e, n.id, s))); } } }, [el('summary', { text: 'Ended before ' + (S.as_of ? day(S.as_of) : 'today') + ' · ' + ended.length }), ul]);
  return d;
}
function panel() {
  const p = $('gx-panel'), n = G.nodes.get(S.sel || S.node); if (!n) return;
  if (G.route) return routePanel();
  const es = data().edges.filter((e) => e.source === n.id || e.target === n.id);
  // grouped by family, in the sectors' order; at the centre each family in its members' order, the open one unfolded
  const rank = {}; for (const list of Object.values(G.fam || {})) list.forEach((m, i) => { rank[m.id] = i; });
  const other = (e) => e.source === n.id ? e.target : e.source, groups = {};
  for (const e of es) (groups[FAMILY[e.kind] || 'rel'] = groups[FAMILY[e.kind] || 'rel'] || []).push(e);
  const few = es.length <= 12;
  const sections = Object.keys(RINGS).filter((f) => groups[f]).map((f) => {
    const list = groups[f].sort((a, b) => (n.id === S.node ? (rank[other(a)] ?? 1e9) - (rank[other(b)] ?? 1e9) : 0) || a.kind.localeCompare(b.kind) || String(b.last_seen || '').localeCompare(String(a.last_seen || '')));
    const d = el('details', { class: 'gx-fsec', 'data-fam': f, open: f === S.open || few ? '' : null }, [el('summary', { text: (() => { const m = new Set(list.map(other)).size; return RINGS[f].name + ' · ' + m + (m !== list.length ? ' (' + list.length + ' connections)' : ''); })() }),
      el('ul', { class: 'gx-conn', 'aria-label': RINGS[f].name + ' of ' + n.label + ', each with its filing' }, list.map((e) => edgeRow(e, n.id))),
      f === 'sub' ? el('p', { class: 'gx-ex21 muted small', text: EX21_CAVEAT }) : null]);
    // only the reader's own toggle moves the open family: a section built open fires 'toggle' too, and two of those
    // would hand the open family back and forth for ever
    const built = d.open;
    if (n.id === S.node) d.addEventListener('toggle', () => { if (d.open === built) return; if (d.open && S.open !== f) { S.open = f; syncUrl(); draw(); } else if (!d.open && S.open === f) { S.open = null; syncUrl(); draw(); } });
    return d;
  });
  const href = nodeHref(n), a = n.attrs || {};
  const facts = [KINDS[n.kind] ? KINDS[n.kind].name : n.kind, idLine(n), a.ticker, n.kind === 'security' ? a.symbol : null, a.sic_code ? 'SIC ' + a.sic_code : null, a.isin, a.class, n.kind === 'security' && Array.isArray(a.classes) ? a.classes.join(', ') : null, n.kind === 'venue' && a.operating_mic ? 'operating MIC ' + a.operating_mic : null, a.country].filter(Boolean).join(' · ');
  fill(p, [handle(),
    el('h2', { id: 'gx-panel-h', text: n.label }),
    el('p', { class: 'gx-facts', text: facts }),
    n.kind === 'person' && a.roles ? el('p', { class: 'gx-facts', text: [].concat(a.roles).join('; ') }) : null,
    symbolsLine(n),
    el('p', { class: 'gx-acts' }, [
      n.id !== S.node ? el('button', { type: 'button', class: 'btn small', text: 'Centre here', title: !key() && n.kind !== 'company' ? 'Needs a free key: without one the graph centres on the showcase companies only.' : null, on: { click: () => recentre(n.id) } }) : null,
      !G.expanded.has(n.id) && n.id !== S.node ? el('button', { type: 'button', class: 'btn small', text: 'Expand', on: { click: () => expand(n.id) } }) : null,
      href ? el('a', { class: 'btn small', href, text: 'Open its page' }) : null]),
    el('p', { class: 'gx-count', text: es.length + ' connection' + (es.length === 1 ? '' : 's') + ' shown' + (S.as_of ? ' as of ' + day(S.as_of) : '') }),
    // a US venue lists no classes by contract (graph.md, listed_on): say where they are (PM, 18 Dec)
    n.kind === 'venue' && a.country === 'US' ? el('p', { class: 'gx-facts gx-usven', text: 'US listings are read per company from its 10-K and 10-Q covers; open a company to see its classes.' }) : null,
    ...sections,
    endedSection(n),
    es.length > 2 ? el('button', { type: 'button', class: 'linkish gx-all', text: 'All ' + es.length + ' connections', on: { click: () => { p.dataset.sheet = 'full'; const b = p.querySelector('.gx-handle'); if (b) { b.setAttribute('aria-expanded', 'true'); b.setAttribute('aria-label', SHEET_NAME.full); } } } }) : null]);
}
function select(id, focus) {
  if (!G.nodes.has(id)) return;
  // a member of a folded family: its family opens, so it is drawn where it belongs
  const f = id !== S.node && ((rings(data().nodes, data().edges, S.node)[id] || {}).ring);
  S.sel = id; if (f && f !== S.open && FANS) { S.open = f; syncUrl(); draw(); } else { syncUrl(); if (R) R.select(id); panel(); }
  if (focus) { const h = $('gx-panel').querySelector('h2'); h.setAttribute('tabindex', '-1'); h.focus({ preventScroll: true }); }
}
function recentre(id) { S.full.clear(); S.open = null; S.node = id; S.sel = id; S.to = null; $('gx-to').value = ''; pos = {}; load(true); }

/* ---- the list view: the same nodes and edges as tables ---- */
function list() {
  const b = $('gx-list-body'); if (S.view !== 'list') { b.textContent = ''; return; }
  const v = data(), ns = v.nodes.slice().sort((a, c) => (c.shown_edges || 0) - (a.shown_edges || 0) || a.label.localeCompare(c.label));
  fill(b, [
    el('h3', { text: ns.length + ' node' + (ns.length === 1 ? '' : 's') + ', in order of connections shown' }),
    el('div', { class: 'tw' }, [el('table', { class: 'gx-t', id: 'gx-list-nodes' }, [el('thead', {}, [el('tr', {}, ['Name', 'Kind', 'Id', 'Connections shown'].map((h) => el('th', { scope: 'col', text: h })))]),
      el('tbody', {}, ns.map((n) => el('tr', { 'data-id': n.id }, [el('td', {}, [el('button', { type: 'button', class: 'linkish', text: n.label, on: { click: () => { setView('graph'); select(n.id, true); } } })]), el('td', { text: KINDS[n.kind] ? KINDS[n.kind].name : n.kind }), el('td', { text: idLine(n) }), el('td', { class: 'n', text: String(n.shown_edges || 0) })])))])]),
    el('h3', { text: v.edges.length + ' connection' + (v.edges.length === 1 ? '' : 's') + ', each with its filing' }),
    el('div', { class: 'tw' }, [el('table', { class: 'gx-t', id: 'gx-list-edges' }, [el('thead', {}, [el('tr', {}, ['From', 'Relation', 'To', 'In force', 'Filing'].map((h) => el('th', { scope: 'col', text: h })))]),
      el('tbody', {}, v.edges.map((e) => el('tr', { 'data-id': e.id }, [el('td', { text: (G.nodes.get(e.source) || {}).label || e.source }), el('td', { text: REL[e.kind] || e.kind }), el('td', { text: (G.nodes.get(e.target) || {}).label || e.target }), el('td', { class: 'gx-nw', text: span(e) + (e.unconfirmed ? ' · ' + uncText(e.unconfirmed) : '') }), el('td', {}, [cite(e.citation), ...boxCite(e)])])))])])]);
}
function setView(v) {
  S.view = v; syncUrl();
  document.querySelectorAll('.gx-views button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.view === v)));
  $('gx-list').hidden = v !== 'list'; $('gx-stage').hidden = v === 'list'; list();
  if (R) (v === 'list' ? R.pause() : R.resume());
}

/* ---- the legend: shapes, what size means, and what a cap left out ---- */
function legend() {
  const m = (capped() && G.at.get(S.as_of || '')) || G.meta || {}, c = m.counts || {}, om = c.omitted_nodes_by_kind || {}, kb = m.kept_by || {}; // the counts, kept_by and notes of the answer drawn
  const left = Object.keys(om).filter((k) => om[k]).map((k) => om[k].toLocaleString('en-US') + ' ' + (KINDS[k] ? KINDS[k].name.toLowerCase() : k) + (om[k] === 1 ? '' : 's') + (kb[k] ? ' (kept by ' + kb[k] + ')' : ''));
  const style = getComputedStyle(document.documentElement);
  fill($('gx-legend'), [
    el('ul', { class: 'gx-key', 'aria-label': 'Kinds' }, Object.entries(KINDS).map(([k, d]) => el('li', {}, [shapeSvg(d.shape, 14, style.getPropertyValue(d.tint).trim()), d.name]))),
    el('p', { class: 'gx-size', text: 'Each family is one ring until opened: its button or its ring opens it, Esc folds it. ' + sizeNote + ' Thin lines are connections; hover or focus one for its filing.' }),
    m.truncated ? el('p', { class: 'gx-trunc', text: 'Capped at ' + (m.nodes || []).length + ' nodes. Left out: ' + (left.join('; ') || 'some nodes') + '.' }) : null]);
  const capd = Object.entries(G.ringTotals || {}).filter(([f, t]) => f === S.open && t.shown && t.shown < t.total); // only the open family is drawn, so only it can be capped
  if (capd.length) $('gx-legend').append(el('p', { class: 'gx-capped' }, capd.flatMap(([f, t], i) => [i ? ' · ' : '', RINGS[f].name + ': the first ' + t.shown + ' of ' + t.total + ' shown. ', el('button', { type: 'button', class: 'linkish', text: 'Show all ' + t.total, on: { click: () => showAll(f) } })])));
  $('gx-notes').textContent = (m.notes || []).join(' ');
  const shown = new Set([...G.nodes.values()].map((n) => n.kind)), fams = new Set([...G.edges.values()].map((e) => FAMILY[e.kind] || 'rel'));
  let key = $('gx-key'); if (!key) { key = el('details', { class: 'gx-keyfloat', id: 'gx-key' }); let seen = false; try { seen = localStorage.getItem('gx-key-seen') === '1'; localStorage.setItem('gx-key-seen', '1'); } catch (e) {} if (!seen && FANS) key.open = true; if (FANS) $('gx-canvas').append(key); else $('gx-canvas').after(key); } // on a phone the key opens below the canvas, never over it
  const line = (f, t) => el('li', {}, [el('i', { class: 'gx-ln gx-ln-' + f, 'aria-hidden': 'true' }), t]);
  fill(key, [el('summary', { text: 'Key' }),
    el('ul', {}, Object.entries(KINDS).filter(([k]) => shown.has(k)).map(([k, d]) => el('li', {}, [shapeSvg(d.shape, 12, style.getPropertyValue(d.tint).trim()), d.name]))),
    el('ul', {}, [fams.has('gov') ? line('gov', 'role (Forms 3, 4, 5)') : null, fams.has('hold') ? line('hold', 'holding (the value as filed is in the panel)') : null, fams.has('sub') ? line('sub', 'subsidiary (Exhibit 21)') : null, fams.has('sec') || fams.has('rel') || fams.has('place') ? line('thin', 'listing, address or EIN') : null, data().edges.some((e) => e.unconfirmed) ? line('unc', 'a role not confirmed by its latest filing') : null,
      [...G.edges.values()].some((e) => (e.spans || []).some((x) => COVER_END.has(x.to_basis))) ? el('li', { class: 'gx-key-cover' }, 'A 12(b) class that left the cover: its 10-K and 10-Q covers stopped listing it, or its issuer stopped filing them. It may still trade.') : null].filter(Boolean)),
    el('p', { text: 'A ring is a family; open it to see who is in it' })]);
}

/* ---- an edge's filing under the pointer (hover or focus in the renderer) ---- */
function edgeTip(e, x, y) {
  const t = $('gx-tip'); if (!e) { t.hidden = true; return; }
  const s = G.nodes.get(e.source) || {}, d = G.nodes.get(e.target) || {}, c = e.citation || {};
  t.textContent = (s.label || e.source) + ' ' + (REL[e.kind] || e.kind) + ' ' + (d.label || e.target) + ' · ' + formName(c.form) + ', filed ' + day(c.filed_date);
  t.style.transform = 'translate(' + Math.round(x + 12) + 'px,' + Math.round(y + 12) + 'px)'; t.hidden = false;
}

/* ---- "How are A and B connected?": the route, each hop cited ---- */
async function path() {
  if (!S.to) return;
  if (!key()) { G.route = null; routeMsg(['Paths need a free key. ', el('a', { href: '/account/', text: 'Get one' }), ' and connect it in the Explorer.']); return; }
  routeMsg(['Looking for a route…']);
  const p = new URLSearchParams({ from: S.node, to: S.to, max_hops: '4' }); if (S.as_of) p.set('as_of', S.as_of);
  const r = await api('/v1/graph/path?' + p);
  if (!r.ok) { routeMsg([(r.b.error && r.b.error.message) || 'The route could not be found right now.']); return; }
  const b = r.b;
  if (!b.found) { G.route = null; routeMsg([b.complete === false ? 'No route found within ' + (b.searched_hops || 4) + ' hop' + (b.searched_hops === 1 ? '' : 's') + ' in the time allowed.' : 'No route within 4 hops' + (S.as_of ? ' as of ' + day(S.as_of) : '') + '.']); if (R) R.route(null); return; }
  const best = b.paths[0];
  merge({ nodes: best.nodes, edges: best.edges });
  G.route = { nodes: best.nodes.map((n) => n.id), edges: best.edges.map((e) => e.id), paths: b.paths };
  draw();
}
function routeMsg(kids) { fill($('gx-panel'), [handle(), el('h2', { id: 'gx-panel-h', text: 'Route to ' + ($('gx-to').value || S.to) }), el('p', { class: 'gx-facts' }, kids)]); }
function routePanel() {
  const p = $('gx-panel'), rt = G.route, ns = rt.nodes.map((id) => G.nodes.get(id));
  const hops = rt.edges.map((id) => G.edges.get(id));
  fill(p, [handle(), el('h2', { id: 'gx-panel-h', text: ns[0].label + ' to ' + ns[ns.length - 1].label }),
    el('p', { class: 'gx-count', text: hops.length + ' hop' + (hops.length === 1 ? '' : 's') + (rt.paths.length > 1 ? ', the first of ' + rt.paths.length + ' shortest routes' : '') + (S.as_of ? ', as of ' + day(S.as_of) : '') }),
    el('ol', { class: 'gx-route' }, hops.map((e, i) => el('li', {}, [el('b', { text: ns[i].label }), ' ', e.source === ns[i].id ? REL[e.kind] || e.kind : 'has as ' + (INV[e.kind] || e.kind), ' ', el('b', { text: ns[i + 1].label }), el('span', { class: 'gx-sub' }, [cite(e.citation)])]))),
    el('p', { class: 'gx-acts' }, [el('button', { type: 'button', class: 'btn small', text: 'Clear the route', on: { click: () => { S.to = null; $('gx-to').value = ''; G.route = null; syncUrl(); draw(); } } })])]);
}

/* ---- the time strip: quarter ends from 2009 to today ---- */
// the slider's quarter ends, from a start to today; with a history it starts a quarter before the large families'
// first coverage (a place link or a security alone does not set the scale), or at an earlier date the URL names
const quarters = (from) => { const out = [], now = new Date(); for (let y = +from.slice(0, 4); y <= now.getUTCFullYear(); y++) for (const md of ['03-31', '06-30', '09-30', '12-31']) { const d = y + '-' + md; if (d >= from && new Date(d) < now) out.push(d); } return out; };
let QS = quarters('2009-03-31'), setRange = () => {};
const BIG = ['officer_of', 'director_of', 'ten_pct_owner_of', 'activist_stake', 'holds', 'fund_holds', 'subsidiary_of'];
function rangeStart() {
  const f = BIG.map((k) => G.cov && G.cov[k] && G.cov[k].from).filter(Boolean).sort()[0]; if (!f) return '2009-03-31';
  const q = quarters('2009-03-31').filter((t) => t < f), s = q[q.length - 1] || '2009-03-31';
  return S.as_of && S.as_of < s ? quarters('2009-03-31').filter((t) => t <= S.as_of).pop() || '2009-03-31' : s;
}
function timeStrip() {
  const r = $('gx-asof');
  const at = (d) => d ? Math.max(0, QS.findIndex((q) => q >= d)) : QS.length;
  const lbl = (i) => i >= QS.length ? 'today' : day(S.as_of && at(S.as_of) === i && S.as_of < QS[i] ? S.as_of : QS[i]);
  const show = () => { const i = +r.value; $('gx-asof-label').textContent = lbl(i); r.setAttribute('aria-valuetext', lbl(i)); };
  // the years under the slider, where each year's first quarter end sits: as many as fit with room between them (the
  // same budget as the graph's names: none drawn on another), so every 2nd, 3rd or 4th year on a narrow strip
  // "from <date>" at the left end, and the years clear of it
  const ticks = el('div', { class: 'gx-ticks', 'aria-hidden': 'true' }); r.after(ticks);
  const years = () => {
    const w = ticks.clientWidth, n = QS.length / 4, step = [1, 2, 3, 4, 5, 6, 8].find((k) => w / n * k >= 46) || 10, from = el('span', { class: 'gx-from', text: 'from ' + day(QS[0]) });
    ticks.replaceChildren(from); const fw = from.offsetWidth;
    ticks.append(...QS.map((q, i) => [q, i]).filter(([q, i]) => q.slice(5) === '03-31' && (+q.slice(0, 4) - 2009) % step === 0 && i / QS.length * w - 16 > fw + 8).map(([q, i]) => el('span', { style: 'left:' + (i / QS.length * 100).toFixed(2) + '%', text: q.slice(0, 4) })));
  };
  new ResizeObserver(years).observe(ticks);
  setRange = (from) => { QS = quarters(from); r.max = String(QS.length); r.value = String(S.as_of ? at(S.as_of) : QS.length); show(); years(); }; // the last step is today
  setRange(QS[0]);
  let t = null;
  const go = () => { const i = +r.value; S.as_of = i >= QS.length ? null : QS[i]; show(); clearTimeout(t); if (G.meta && G.meta.history) { syncUrl(); draw(); return; } t = setTimeout(() => load(true), 250); }; // a history is filtered here, no request
  r.addEventListener('input', go);
  $('gx-prev').onclick = () => { r.value = String(Math.max(0, +r.value - 1)); go(); };
  $('gx-next').onclick = () => { r.value = String(Math.min(QS.length, +r.value + 1)); go(); };
  $('gx-today').onclick = () => { r.value = String(QS.length); go(); };
}

/* ---- the strip with a history: what each quarter added and ended, and where nothing is loaded ---- */
// coverage is per kind of connection: before its date nothing of that kind is loaded, which is not the same as none
const COV = { officer_of: 'officers', director_of: 'directors', ten_pct_owner_of: '10% owners', subsidiary_of: 'subsidiaries (Exhibit 21)', holds: 'holders (13F)', fund_holds: 'fund holdings (N-PORT)', activist_stake: '13D/G stakes', issues: 'securities (12(b) covers, Form 25)' };
const COV_ROWS = ['gov', 'hold', 'sub'], NOTE = 'Each connection as its filings showed it on that date.';
// 13F and N-PORT are loaded from the first filing held (from_filed), the others from from
const covFrom = (v) => v && (v.from_filed || v.from);
function histStrip() {
  const svg = $('gx-hist'), note = $('gx-asof-note'), about = $('gx-about');
  if (!G.cov) { svg.hidden = about.hidden = !!G.meta; note.textContent = NOTE; return; }
  const d = asOf(), ok = (e) => [e.source, e.target].every((id) => id === S.node || S.kinds.has((G.nodes.get(id) || {}).kind));
  const es = [...G.edges.values()].filter(ok), i = S.as_of ? Math.max(0, QS.findIndex((q) => q >= S.as_of)) : QS.length;
  const NS = 'http://www.w3.org/2000/svg', mk = (t, a) => { const x = document.createElementNS(NS, t); for (const k in a) x.setAttribute(k, a[k]); return x; };
  svg.hidden = false;
  const w = svg.clientWidth || 600, x = (j) => 8 + j / QS.length * (w - 16), q = (iso) => { const j = QS.findIndex((t) => t >= iso); return j < 0 ? QS.length : j; }, kids = [];
  svg.setAttribute('viewBox', '0 0 ' + w + ' 46');
  // per quarter: above the line what a filing first showed (a start in the first filing we hold is not an addition),
  // below it what a filing ended (a departure, or the Section 16 box: by that filing's date). A rule's end (two years
  // without a filing, no 13F report by the deadline) is a gap, not an exit, and is not drawn
  const add = new Array(QS.length + 1).fill(0), end = add.slice();
  for (const sp of es.flatMap((e) => e.spans || [])) { if (sp.from && sp.from_basis === 'filing' && sp.from <= today()) add[q(sp.from)]++; if (sp.to && (sp.to_basis === 'filing' || sp.to_basis === 'no_longer_subject') && sp.to <= today()) end[q(sp.to)]++; }
  const max = Math.max(1, ...add, ...end), bw = Math.max(1.5, (w - 16) / QS.length * 0.6), mid = 16, h = 13;
  add.forEach((n, j) => { if (n) kids.push(mk('rect', { x: x(j) - bw / 2, y: mid - n / max * h, width: bw, height: n / max * h, class: 'gx-bar-add' })); if (end[j]) kids.push(mk('rect', { x: x(j) - bw / 2, y: mid + 1, width: bw, height: end[j] / max * h, class: 'gx-bar-end' })); });
  kids.push(mk('line', { x1: x(0), x2: x(QS.length), y1: mid + 0.5, y2: mid + 0.5, class: 'gx-hist-base' }));
  // a row per family: hatched where nothing of it is loaded, light where part of it is, solid where all of it is
  COV_ROWS.filter((f) => Object.keys(G.cov).some((k) => FAMILY[k] === f && covFrom(G.cov[k]))).forEach((f, r) => {
    const fr = Object.entries(G.cov).filter(([k]) => FAMILY[k] === f).map(([, v]) => covFrom(v)).filter(Boolean).sort(), a = x(q(fr[0])), b = x(q(fr[fr.length - 1])), y = 34 + r * 4;
    kids.push(mk('rect', { x: x(0), y, width: Math.max(0, a - x(0)), height: 3, class: 'gx-cov-none' }), mk('rect', { x: a, y, width: Math.max(0, b - a), height: 3, class: 'gx-cov-part' }), mk('rect', { x: b, y, width: Math.max(0, x(QS.length) - b), height: 3, class: 'gx-cov-all' }));
  });
  kids.push(mk('line', { x1: x(i), x2: x(i), y1: 0, y2: 30, class: 'gx-hist-now' }));
  const defs = mk('defs', {}), hatch = mk('pattern', { id: 'gx-hatch', width: 4, height: 4, patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(45)' });
  hatch.append(mk('line', { x1: 0, y1: 0, x2: 0, y2: 4, class: 'gx-hatch-line' })); defs.append(hatch);
  svg.replaceChildren(defs, ...kids);
  // in words, for everyone (the drawing is decoration for those who can see it)
  const missing = Object.entries(G.cov).filter(([, v]) => covFrom(v) && covFrom(v) > d).sort((a, b) => covFrom(a[1]).localeCompare(covFrom(b[1])))
    .map(([k, v]) => (COV[k] || REL[k] || k) + ' ' + day(covFrom(v)) + (v.from_filed ? ' (filed for periods from ' + day(v.from) + ')' : ''));
  // one line in view; the cap and what is not loaded yet behind "About this date"
  const n = data().edges.length, wait = capped() && !G.at.get(S.as_of || ''), when = S.as_of ? day(S.as_of) : 'today';
  note.textContent = n + ' connection' + (n === 1 ? '' : 's') + ' in force ' + (S.as_of ? 'on ' + day(S.as_of) : 'today') + ' · ' + add[i] + ' started, ' + end[i] + ' ended by a filing this quarter' + (wait ? ' · loading the full picture for ' + when : '');
  $('gx-about-text').textContent = [capped() ? (wait ? 'The history is capped: the full picture for ' + when + ' is loading from the API.' : 'The history is capped, so this date is drawn from the API as of that day.') : '',
    missing.length ? 'Not loaded before their first filings held: ' + missing.join(', ') + '. Before those dates none are shown, which is not the same as none.' : ''].filter(Boolean).join(' ') || NOTE;
}

/* ---- the searches: one typeahead across kinds with a key; companies only without ---- */
function combo(input, listId, pick) {
  const box = $(listId); let items = [], act = -1, t = null, my = 0;
  const close = () => { box.hidden = true; input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant'); act = -1; };
  const paint = () => { box.replaceChildren(...items.map((it, i) => el('li', { id: listId + '-' + i, role: 'option', 'aria-selected': String(i === act), on: { mousedown: (e) => { e.preventDefault(); choose(i); } } }, [shapeSvg((KINDS[it.kind] || KINDS.org).shape, 12, 'currentColor'), el('span', { text: it.label }), el('span', { class: 'gx-sub', text: (KINDS[it.kind] || {}).name || it.kind })]))); box.hidden = !items.length; input.setAttribute('aria-expanded', String(!!items.length)); if (act > -1) input.setAttribute('aria-activedescendant', listId + '-' + act); };
  const choose = (i) => { const it = items[i]; if (!it) return; input.value = it.label; close(); pick(it); };
  // one disabled line in place of the options: searching, no match, or why the search failed (QA F-072, F-074)
  const say = (text) => { items = []; act = -1; input.removeAttribute('aria-activedescendant'); box.replaceChildren(el('li', { class: 'gx-none', role: 'option', 'aria-disabled': 'true', text })); box.hidden = false; input.setAttribute('aria-expanded', 'true'); };
  input.addEventListener('input', () => {
    clearTimeout(t); const q = input.value.trim(); if (q.length < 2) { items = []; paint(); return; }
    say('Searching…');
    t = setTimeout(async () => {
      const m = ++my;
      // the public search takes no limit (a limit answered 422 and the box stayed empty: QA F-072): the first 8 here
      const r = key() ? await api('/v1/graph/nodes?limit=8&q=' + encodeURIComponent(q)) : await api('/v1/public/companies/search?view=compact&q=' + encodeURIComponent(q));
      if (m !== my) return;
      if (!r.ok) { say(r.status === 429 ? 'Search could not load right now; try again in a minute' : 'Search could not load right now'); return; }
      items = key() ? r.b.data || [] : (r.b.data || []).filter((c) => c.cik).slice(0, 8).map((c) => ({ id: 'company:' + String(c.cik).padStart(10, '0'), kind: 'company', label: c.display_name || c.name || c.legal_name }));
      act = -1; if (items.length) paint(); else say('No matches');
    }, 180);
  });
  input.addEventListener('keydown', (e) => {
    if (box.hidden) return;
    if (e.key === 'ArrowDown') { act = Math.min(items.length - 1, act + 1); paint(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { act = Math.max(0, act - 1); paint(); e.preventDefault(); }
    else if (e.key === 'Enter' && act > -1) { choose(act); e.preventDefault(); }
    else if (e.key === 'Escape') close();
  });
  input.addEventListener('blur', () => setTimeout(close, 120));
  input.form.addEventListener('submit', (e) => { e.preventDefault(); if (items.length) choose(act > -1 ? act : 0); });
}

/* ---- wiring ---- */
function kindFilters() {
  const f = $('gx-kinds'), style = getComputedStyle(document.documentElement);
  for (const [k, d] of Object.entries(KINDS)) {
    const c = el('input', { type: 'checkbox', value: k, on: { change: () => { c.checked ? S.kinds.add(k) : S.kinds.delete(k); syncUrl(); draw(); } } }); c.checked = S.kinds.has(k);
    f.append(el('label', {}, [c, shapeSvg(d.shape, 12, style.getPropertyValue(d.tint).trim()), d.name]));
  }
}
document.querySelectorAll('input[name=gx-depth]').forEach((r) => { r.checked = +r.value === S.depth; r.addEventListener('change', () => { if (!key() && r.value === '2') { status('Two steps out needs a free key.'); document.querySelector('input[name=gx-depth][value="1"]').checked = true; return; } S.depth = +r.value; pos = {}; load(true); }); });
document.querySelectorAll('.gx-views button').forEach((b) => b.addEventListener('click', () => setView(b.dataset.view)));
$('gx-kinds-box').addEventListener('toggle', (e) => { if (e.target.open) e.target.querySelector('input').focus(); }); // an opened menu takes the focus
$('gx-canvas').addEventListener('keydown', (e) => { if (e.key === 'Escape' && S.open) { e.preventDefault(); toggleFamily(S.open); } });
document.addEventListener('visibilitychange', () => { if (R) (document.hidden || S.view === 'list' ? R.pause() : R.resume()); });
reduce.addEventListener && reduce.addEventListener('change', () => location.reload());
combo($('gx-center'), 'gx-center-list', (it) => recentre(it.id));
combo($('gx-to'), 'gx-to-list', (it) => { S.to = it.id; syncUrl(); path(); });
if (!key()) { $('gx-to').placeholder = 'Paths need a free key'; }
// on a phone the canvas takes exactly the screen above the sheet's peek (a quarter of the height)
function phoneFit() {
  const c = $('gx-canvas');
  if (!matchMedia('(max-width: 860px)').matches) { c.style.height = ''; return; }
  const top = c.getBoundingClientRect().top + scrollY;
  c.style.height = Math.max(280, Math.round(innerHeight * 0.75 - top - 8)) + 'px';
}
addEventListener('resize', phoneFit);
kindFilters(); timeStrip(); setView(S.view); phoneFit(); load(true);
