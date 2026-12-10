/* The knowledge graph (G-2; docs/contracts/graph.md, G-1). Companies, people, funds, securities, places,
   nonprofits and organisations as one graph as of a date, every connection cited to its sec.gov/Archives filing.
   This file is the page: the state in the URL, the API calls, the panel, the list view, the time strip and the
   searches. The drawing is a renderer loaded on demand: three.js (gl.js) where WebGL works and motion is welcome,
   else the SVG one (svg.js). Both draw from the same nodes, edges and layout (layout.worker.js), and the list view
   is the same data as a table, so nothing is only in the picture. Text from the API goes in by textContent. */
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

// the kinds, each with its shape (drawn the same way in both renderers, the legend and the filters) and its tint
export const KINDS = {
  company: { name: 'Company', shape: 'cube', tint: '--cat-5' },
  person: { name: 'Person', shape: 'sphere', tint: '--cat-1' },
  fund: { name: 'Fund', shape: 'octahedron', tint: '--cat-2' },
  security: { name: 'Security', shape: 'coin', tint: '--cat-8' },
  place: { name: 'Place', shape: 'pin', tint: '--slate' },
  nonprofit: { name: 'Nonprofit', shape: 'ring', tint: '--cat-4' },
  org: { name: 'Other organisation', shape: 'hexagon', tint: '--stone' }
};
// the relation in words, read from source to target
const REL = {
  officer_of: 'officer of', director_of: 'director of', ten_pct_owner_of: '10% owner of', holds: 'holds (13F)',
  fund_holds: 'holds (N-PORT)', subsidiary_of: 'subsidiary of', activist_stake: 'stake in (13D/G)', issues: 'issues',
  listed_on: 'listed in', located_in: 'located in', same_ein: 'same EIN as'
};
// the same relation read from the target's side, for the panel of the node a connection points at
const INV = {
  officer_of: 'officer', director_of: 'director', ten_pct_owner_of: '10% owner', holds: 'held by (13F)', fund_holds: 'held by (N-PORT)',
  subsidiary_of: 'subsidiary', activist_stake: 'stake held by (13D/G)', issues: 'issued by', listed_on: 'lists', located_in: 'location of', same_ein: 'same EIN as'
};
// each relation's family: the rings around the centre, and each family's line style (never colour alone)
export const FAMILY = {
  officer_of: 'gov', director_of: 'gov', ten_pct_owner_of: 'gov', holds: 'hold', fund_holds: 'hold', activist_stake: 'hold',
  subsidiary_of: 'sub', issues: 'sec', listed_on: 'sec', same_ein: 'rel', located_in: 'place'
};
// the families, in the order of their sectors around the centre and of the panel's sections
export const RINGS = {
  gov: { name: 'Board and officers', rank: 0 },
  hold: { name: 'Holders', rank: 1 },
  sub: { name: 'Subsidiaries', rank: 2 },
  sec: { name: 'Securities and listings', rank: 3 },
  rel: { name: 'Same EIN', rank: 4 },
  place: { name: 'Place', rank: 5 }
};
// a node's ring: the family of its strongest tie to the centre (governance first), or, two steps out, its parent's
export function rings(nodes, edges, center) {
  const out = {}, byNode = new Map();
  for (const e of edges) for (const [a, b] of [[e.source, e.target], [e.target, e.source]]) { if (!byNode.has(a)) byNode.set(a, []); byNode.get(a).push([b, e]); }
  for (const [other, e] of byNode.get(center) || []) {
    const f = FAMILY[e.kind] || 'rel';
    if (!out[other] || RINGS[f].rank < RINGS[out[other].ring].rank) out[other] = { ring: f };
  }
  for (const n of nodes) if (n.id !== center && !out[n.id]) {
    const parent = (byNode.get(n.id) || []).map(([o]) => o).find((o) => out[o] && out[o].ring);
    out[n.id] = parent ? { parent } : { ring: 'rel' };
  }
  return out;
}
// a small 2D drawing of each shape, for the legend, the filters and the SVG renderer
export function shapeSvg(shape, size, fill) {
  const NS = 'http://www.w3.org/2000/svg', s = document.createElementNS(NS, 'svg');
  s.setAttribute('viewBox', '-10 -10 20 20'); s.setAttribute('width', size); s.setAttribute('height', size); s.setAttribute('aria-hidden', 'true');
  const p = document.createElementNS(NS, 'path'); p.setAttribute('d', SHAPE_D[shape]); p.setAttribute('fill', fill);
  if (shape === 'ring') { p.setAttribute('fill', 'none'); p.setAttribute('stroke', fill); p.setAttribute('stroke-width', '3.4'); }
  s.append(p); return s;
}
export const SHAPE_D = {
  cube: 'M-7-7H7V7H-7Z', sphere: 'M0-8A8 8 0 1 1 0 8A8 8 0 1 1 0-8Z', octahedron: 'M0-9L9 0L0 9L-9 0Z',
  coin: 'M-9 0A9 4.5 0 1 1 9 0A9 4.5 0 1 1-9 0Z', pin: 'M0 9L-7-5A7 7 0 1 1 7-5Z', ring: 'M0-6.5A6.5 6.5 0 1 1 0 6.5A6.5 6.5 0 1 1 0-6.5Z',
  hexagon: 'M-8 0L-4-7H4L8 0L4 7H-4Z'
};

/* ---- state, in the URL ---- */
const Q = new URLSearchParams(location.search);
const S = {
  node: /^[a-z]+:[\w:.-]{1,60}$/.test(Q.get('node') || '') ? Q.get('node') : 'company:0000320193',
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
function neighbourhood(node, depth) {
  const p = new URLSearchParams({ node });
  if (S.as_of) p.set('as_of', S.as_of);
  if (key()) { p.set('depth', String(depth)); p.set('limit', '150'); if (S.kinds.size !== Object.keys(KINDS).length) p.set('kinds', [...S.kinds].join(',')); return api('/v1/graph/neighborhood?' + p); }
  return api('/v1/public/graph/neighborhood?' + p);
}

/* ---- the graph held on the page: the centre's neighbourhood plus whatever was expanded ---- */
const G = { nodes: new Map(), edges: new Map(), meta: null, expanded: new Set(), route: null };
function merge(b, replace) {
  if (replace) { G.nodes.clear(); G.edges.clear(); G.expanded.clear(); }
  for (const n of b.nodes || []) G.nodes.set(n.id, Object.assign({}, G.nodes.get(n.id), n));
  for (const e of b.edges || []) G.edges.set(e.id, e);
  // edge_count is per response; on a merged page it is recounted here, still a count of what is shown
  const c = new Map(); for (const e of G.edges.values()) for (const id of [e.source, e.target]) c.set(id, (c.get(id) || 0) + 1);
  for (const n of G.nodes.values()) n.shown_edges = c.get(n.id) || 0;
}
// what the response holds, as the kinds filter leaves it: the list view and the panel use all of it
function data() {
  const ns = [...G.nodes.values()].filter((n) => S.kinds.has(n.kind) || n.id === S.node), ids = new Set(ns.map((n) => n.id));
  return { nodes: ns, edges: [...G.edges.values()].filter((e) => ids.has(e.source) && ids.has(e.target)) };
}
// each family's members in their order: holders by the value as filed on their tie to the centre, people by role
// (the chief executive, officers, directors, 10% owners), the rest by name. A filed figure or a role, never a score.
function families(v) {
  const rg = rings(v.nodes, v.edges, S.node), val = {}, role = {}, fam = {};
  for (const e of v.edges) if (e.source === S.node || e.target === S.node) {
    const o = e.source === S.node ? e.target : e.source, t = (e.attrs || {}).title || '';
    val[o] = Math.max(val[o] || 0, (e.attrs || {}).value_usd || 0);
    role[o] = Math.min(role[o] == null ? 9 : role[o], /chief executive|\bceo\b/i.test(t) ? 0 : e.kind === 'officer_of' ? 1 : e.kind === 'director_of' ? 2 : 3);
  }
  for (const n of v.nodes) { const r = (rg[n.id] || {}).ring; if (r && n.id !== S.node) (fam[r] = fam[r] || []).push(n); }
  const by = { hold: (a, b) => (val[b.id] || 0) - (val[a.id] || 0), gov: (a, b) => role[a.id] - role[b.id] };
  for (const [f, list] of Object.entries(fam)) list.sort((a, b) => (by[f] ? by[f](a, b) : 0) || a.label.localeCompare(b.label));
  return { rg, fam };
}
// what is drawn: the centre and one hub per family; the open family's members (its first RING_CAP until the reader
// asks for all); a route, the selection, and two steps out only from a member that was expanded or is selected.
// On a phone, families only: a family's members open in the sheet instead.
const RING_CAP = 20, FANS = !matchMedia('(max-width: 860px)').matches;
function scene() {
  const v = data(), { rg, fam } = families(v), show = new Set([S.node]), order = {}, totals = {};
  if (S.open && !fam[S.open]) S.open = null;
  for (const [f, list] of Object.entries(fam)) {
    list.forEach((n, i) => { order[n.id] = i; });
    const k = f === S.open && FANS ? (S.full.has(f) ? list.length : Math.min(RING_CAP, list.length)) : 0;
    list.slice(0, k).forEach((n) => show.add(n.id)); totals[f] = { shown: k, total: list.length };
  }
  for (const id of G.route ? G.route.nodes : []) show.add(id);
  if (S.sel && FANS) show.add(S.sel);
  for (const n of v.nodes) { const p = (rg[n.id] || {}).parent; if (p && show.has(p) && (G.expanded.has(p) || p === S.sel)) show.add(n.id); }
  const nodes = v.nodes.filter((n) => show.has(n.id)), aggs = Object.keys(RINGS).filter((f) => fam[f]).map((f) => { const c = {}; for (const n of fam[f]) c[n.kind] = (c[n.kind] || 0) + 1; return { id: 'fam:' + f, fam: f, label: RINGS[f].name, count: fam[f].length, marks: fam[f].slice(0, 12).map((n) => n.kind), kind: Object.keys(c).sort((a, b) => c[b] - c[a])[0] }; });
  G.ringTotals = totals; G.fam = fam;
  const top = S.open && FANS ? fam[S.open].slice(0, 8).map((n) => n.id) : [];
  return { nodes, edges: v.edges.filter((e) => show.has(e.source) && show.has(e.target)), aggs, rg, order, top };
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
function webgl() { try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2') || c.getContext('webgl')); } catch (e) { return false; } }
async function renderer() {
  if (R) return R;
  const gl = S.renderer !== 'svg' && webgl();
  const mod = await import(gl ? '/graph/gl.js' : '/graph/svg.js');
  R = mod.mount($('gx-canvas'), { kinds: KINDS, reduce: reduce.matches, onPick: select, onHoverEdge: edgeTip, onShowAll: showAll, onFamily: toggleFamily, labels: $('gx-labels') });
  document.body.dataset.renderer = gl ? 'webgl' : 'svg'; document.body.dataset.motion = reduce.matches ? 'still' : 'move';
  return R;
}
function layout(sc) {
  if (!worker) { worker = new Worker('/graph/layout.worker.js'); worker.onmessage = (m) => { pos = m.data.pos; if (R) R.positions(pos, m.data.done, m.data.sectors); }; }
  worker.postMessage({ center: S.node, open: FANS ? S.open : null, nodes: sc.aggs.map((a) => ({ id: a.id, agg: true, fam: a.fam, label: a.label }))
    .concat(sc.nodes.filter((n) => n.id !== S.node).map((n) => ({ id: n.id, label: n.label, fam: (sc.rg[n.id] || {}).ring, parent: (sc.rg[n.id] || {}).parent, order: sc.order[n.id] == null ? 999 : sc.order[n.id] }))) });
}
function draw() {
  const sc = scene();
  if (R) { R.set(sc.nodes, sc.edges, pos, { center: S.node, totals: G.ringTotals, aggs: sc.aggs, open: FANS ? S.open : null, rg: sc.rg, top: sc.top, all: (() => { const v = data(); return { nodes: v.nodes.length, edges: v.edges.length }; })() }); R.select(S.sel || S.node); R.route(G.route); }
  layout(sc); panel(); list(); legend();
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
    status(r.status === 404 ? 'Nothing with that id is in the data.' : r.status === 403 && !key() ? 'Without a key the graph covers the showcase companies, one step out. A free key opens any company, person, fund or nonprofit, two steps out and paths.' : r.status === 403 ? (e.message || 'This key cannot open that graph.') : r.status === 422 ? (e.message || 'That is not a node id.') : r.status === 429 ? 'Too many requests this minute. Try again in a moment.' : 'The graph could not load. Check the connection and try again.');
    return;
  }
  G.meta = r.b; G.route = null; merge(r.b, replace);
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
  return { company: 'CIK ' + k[1], person: 'CIK ' + k[1], fund: /^S\d+/.test(k[1]) ? 'Series ' + k[1] : 'CIK ' + k[1], security: k.length > 2 ? 'Class named in a Form 25' : 'ISIN ' + k[1],
    place: k[1], nonprofit: (k[1] === 'us' ? 'EIN ' : 'BN ') + k[2], org: k.length > 2 ? 'Listed in an Exhibit 21' : 'CIK ' + k[1] }[n.kind] || n.id;
}
function cite(c) {
  if (!c) return '—';
  const t = formName(c.form) + ', filed ' + day(c.filed_date);
  return ARCHIVE.test(c.url || '') ? el('a', { href: c.url, target: '_blank', rel: 'noopener', text: t + ' ↗' }) : t;
}
// a bare form number reads as a form: "Form 4", "Form 25-NSE"; named forms (10-K, 13F-HR, SCHEDULE 13G) as filed
export function formName(f) { return !f ? 'Filing' : /^\d/.test(f) ? 'Form ' + f : f; }
function span(e) { return e.since || e.until ? (e.since ? day(e.since) : 'not stated') + ' – ' + (e.until ? day(e.until) : 'in force') : e.point_in_time === false ? 'current address' : '—'; }
function edgeRow(e, from) {
  const out = e.source === from, other = G.nodes.get(out ? e.target : e.source) || { label: out ? e.target : e.source };
  const rel = out ? REL[e.kind] || e.kind : INV[e.kind] || e.kind;
  const a = e.attrs || {}, extra = a.title || (a.percent != null ? a.percent + '%' : '') || (a.value_usd != null ? '$' + Math.round(a.value_usd).toLocaleString('en-US') + ' as filed' + (a.quarter ? ', ' + a.quarter : '') : '') || a.jurisdiction || a.mic || '';
  return el('li', { 'data-edge': e.id }, [el('span', { class: 'gx-rel', text: rel + (extra && extra.toLowerCase() !== rel.toLowerCase() ? ' · ' + extra : '') }), el('button', { type: 'button', class: 'linkish', text: other.label, on: { click: () => select(other.id, true) } }),
    el('span', { class: 'gx-sub' }, span(e) === '—' ? [cite(e.citation)] : [span(e), ' · ', cite(e.citation)])]);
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
      el('ul', { class: 'gx-conn', 'aria-label': RINGS[f].name + ' of ' + n.label + ', each with its filing' }, list.map((e) => edgeRow(e, n.id)))]);
    // only the reader's own toggle moves the open family: a section built open fires 'toggle' too, and two of those
    // would hand the open family back and forth for ever
    const built = d.open;
    if (n.id === S.node) d.addEventListener('toggle', () => { if (d.open === built) return; if (d.open && S.open !== f) { S.open = f; syncUrl(); draw(); } else if (!d.open && S.open === f) { S.open = null; syncUrl(); draw(); } });
    return d;
  });
  const href = nodeHref(n), a = n.attrs || {};
  const facts = [KINDS[n.kind] ? KINDS[n.kind].name : n.kind, idLine(n), a.ticker, a.sic_code ? 'SIC ' + a.sic_code : null, a.isin, a.class, a.country].filter(Boolean).join(' · ');
  fill(p, [handle(),
    el('h2', { id: 'gx-panel-h', text: n.label }),
    el('p', { class: 'gx-facts', text: facts }),
    n.kind === 'person' && a.roles ? el('p', { class: 'gx-facts', text: [].concat(a.roles).join('; ') }) : null,
    el('p', { class: 'gx-acts' }, [
      n.id !== S.node ? el('button', { type: 'button', class: 'btn small', text: 'Centre here', on: { click: () => recentre(n.id) } }) : null,
      !G.expanded.has(n.id) && n.id !== S.node ? el('button', { type: 'button', class: 'btn small', text: 'Expand', on: { click: () => expand(n.id) } }) : null,
      href ? el('a', { class: 'btn small', href, text: 'Open its page' }) : null]),
    el('p', { class: 'gx-count', text: es.length + ' connection' + (es.length === 1 ? '' : 's') + ' shown' + (S.as_of ? ' as of ' + day(S.as_of) : '') }),
    ...sections,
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
      el('tbody', {}, v.edges.map((e) => el('tr', { 'data-id': e.id }, [el('td', { text: (G.nodes.get(e.source) || {}).label || e.source }), el('td', { text: REL[e.kind] || e.kind }), el('td', { text: (G.nodes.get(e.target) || {}).label || e.target }), el('td', { class: 'gx-nw', text: span(e) }), el('td', {}, [cite(e.citation)])])))])])]);
}
function setView(v) {
  S.view = v; syncUrl();
  document.querySelectorAll('.gx-views button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.view === v)));
  $('gx-list').hidden = v !== 'list'; $('gx-stage').hidden = v === 'list'; list();
  if (R) (v === 'list' ? R.pause() : R.resume());
}

/* ---- the legend: shapes, what size means, and what a cap left out ---- */
function legend() {
  const m = G.meta || {}, c = m.counts || {}, om = c.omitted_nodes_by_kind || {}, kb = m.kept_by || {};
  const left = Object.keys(om).filter((k) => om[k]).map((k) => om[k].toLocaleString('en-US') + ' ' + (KINDS[k] ? KINDS[k].name.toLowerCase() : k) + (om[k] === 1 ? '' : 's') + (kb[k] ? ' (kept by ' + kb[k] + ')' : ''));
  const style = getComputedStyle(document.documentElement);
  fill($('gx-legend'), [
    el('ul', { class: 'gx-key', 'aria-label': 'Kinds' }, Object.entries(KINDS).map(([k, d]) => el('li', {}, [shapeSvg(d.shape, 14, style.getPropertyValue(d.tint).trim()), d.name]))),
    el('p', { class: 'gx-size', text: 'Each family is one ring until opened: its button or its ring opens it, Esc folds it. Size = number of connections shown, in a narrow range. Thin lines are connections; hover or focus one for its filing.' }),
    m.truncated ? el('p', { class: 'gx-trunc', text: 'Capped at ' + (m.nodes || []).length + ' nodes. Left out: ' + (left.join('; ') || 'some nodes') + '.' }) : null]);
  const capped = Object.entries(G.ringTotals || {}).filter(([f, t]) => f === S.open && t.shown && t.shown < t.total); // only the open family is drawn, so only it can be capped
  if (capped.length) $('gx-legend').append(el('p', { class: 'gx-capped' }, capped.flatMap(([f, t], i) => [i ? ' · ' : '', RINGS[f].name + ': the first ' + t.shown + ' of ' + t.total + ' shown. ', el('button', { type: 'button', class: 'linkish', text: 'Show all ' + t.total, on: { click: () => showAll(f) } })])));
  $('gx-notes').textContent = (m.notes || []).join(' ');
  const shown = new Set([...G.nodes.values()].map((n) => n.kind)), fams = new Set([...G.edges.values()].map((e) => FAMILY[e.kind] || 'rel'));
  let key = $('gx-key'); if (!key) { key = el('details', { class: 'gx-keyfloat', id: 'gx-key' }); let seen = false; try { seen = localStorage.getItem('gx-key-seen') === '1'; localStorage.setItem('gx-key-seen', '1'); } catch (e) {} if (!seen && FANS) key.open = true; if (FANS) $('gx-canvas').append(key); else $('gx-canvas').after(key); } // on a phone the key opens below the canvas, never over it
  const line = (f, t) => el('li', {}, [el('i', { class: 'gx-ln gx-ln-' + f, 'aria-hidden': 'true' }), t]);
  fill(key, [el('summary', { text: 'Key' }),
    el('ul', {}, Object.entries(KINDS).filter(([k]) => shown.has(k)).map(([k, d]) => el('li', {}, [shapeSvg(d.shape, 12, style.getPropertyValue(d.tint).trim()), d.name]))),
    el('ul', {}, [fams.has('gov') ? line('gov', 'role (Forms 3, 4, 5)') : null, fams.has('hold') ? line('hold', 'holding (the value as filed is in the panel)') : null, fams.has('sub') ? line('sub', 'subsidiary (Exhibit 21)') : null, fams.has('sec') || fams.has('rel') || fams.has('place') ? line('thin', 'listing, address or EIN') : null].filter(Boolean)),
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
const QS = (() => { const out = [], now = new Date(); for (let y = 2009; y <= now.getUTCFullYear(); y++) for (const md of ['03-31', '06-30', '09-30', '12-31']) { const d = y + '-' + md; if (new Date(d) < now) out.push(d); } return out; })();
function timeStrip() {
  const r = $('gx-asof'); r.max = String(QS.length); // the last step is today
  const at = (d) => d ? Math.max(0, QS.findIndex((q) => q >= d)) : QS.length;
  const show = () => { const i = +r.value; $('gx-asof-label').textContent = i >= QS.length ? 'today' : day(QS[i]); r.setAttribute('aria-valuetext', i >= QS.length ? 'today' : day(QS[i])); };
  r.value = String(S.as_of ? at(S.as_of) : QS.length); show();
  // a tick per year (every other year on a narrow strip), placed where that year's first quarter end sits
  const ticks = el('div', { class: 'gx-ticks', 'aria-hidden': 'true' }), step = matchMedia('(max-width: 860px)').matches ? 4 : 2;
  QS.forEach((q, i) => { const y = +q.slice(0, 4); if (q.slice(5) === '03-31' && (y - 2009) % step === 0) ticks.append(el('span', { style: 'left:' + (i / QS.length * 100).toFixed(2) + '%', text: String(y) })); });
  r.after(ticks);
  let t = null;
  const go = () => { const i = +r.value; S.as_of = i >= QS.length ? null : QS[i]; show(); clearTimeout(t); t = setTimeout(() => load(true), 250); };
  r.addEventListener('input', go);
  $('gx-prev').onclick = () => { r.value = String(Math.max(0, +r.value - 1)); go(); };
  $('gx-next').onclick = () => { r.value = String(Math.min(QS.length, +r.value + 1)); go(); };
  $('gx-today').onclick = () => { r.value = String(QS.length); go(); };
}

/* ---- the searches: one typeahead across kinds with a key; companies only without ---- */
function combo(input, listId, pick) {
  const box = $(listId); let items = [], act = -1, t = null, my = 0;
  const close = () => { box.hidden = true; input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant'); act = -1; };
  const paint = () => { box.replaceChildren(...items.map((it, i) => el('li', { id: listId + '-' + i, role: 'option', 'aria-selected': String(i === act), on: { mousedown: (e) => { e.preventDefault(); choose(i); } } }, [shapeSvg((KINDS[it.kind] || KINDS.org).shape, 12, 'currentColor'), el('span', { text: it.label }), el('span', { class: 'gx-sub', text: (KINDS[it.kind] || {}).name || it.kind })]))); box.hidden = !items.length; input.setAttribute('aria-expanded', String(!!items.length)); if (act > -1) input.setAttribute('aria-activedescendant', listId + '-' + act); };
  const choose = (i) => { const it = items[i]; if (!it) return; input.value = it.label; close(); pick(it); };
  input.addEventListener('input', () => {
    clearTimeout(t); const q = input.value.trim(); if (q.length < 2) { items = []; paint(); return; }
    t = setTimeout(async () => {
      const m = ++my;
      const r = key() ? await api('/v1/graph/nodes?limit=8&q=' + encodeURIComponent(q)) : await api('/v1/public/companies/search?view=compact&limit=8&q=' + encodeURIComponent(q));
      if (m !== my || !r.ok) return;
      items = key() ? r.b.data || [] : (r.b.data || []).filter((c) => c.cik).map((c) => ({ id: 'company:' + String(c.cik).padStart(10, '0'), kind: 'company', label: c.display_name || c.name || c.legal_name }));
      act = -1; paint();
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
