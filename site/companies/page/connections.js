/* Connections on the company page (G-3): the knowledge graph's depth-1 families view, loaded only when the section
   nears the screen. The same model as /graph/ (model.js), drawn by its SVG renderer only (never three.js here) and laid
   out by its worker: the company in the middle, one ring per family (board and officers, holders, subsidiaries, ...),
   a family opening on its ring or its name. A member opens the knowledge graph centred on it; the link below opens it
   on this company. Every connection is cited on /graph/ and in the API. Text from the API goes in by textContent. */
import { KINDS, scene } from '/graph/model.js';

// the SVG renderer's few styles, here so the company page's own stylesheet carries none of them; letter-spacing
// reset because the page's body spacing resolves to pixels, which inside the SVG become user units (~1px a letter)
const CSS = '.co-graph{position:relative;height:380px;border-radius:4px;background:var(--bg-2);overflow:hidden;touch-action:none;letter-spacing:normal}'
  + '.co-graph .gx-svg{display:block;width:100%;height:100%;cursor:grab}.co-graph .gx-hub,.co-graph .gx-node,.co-graph .gx-t .gx-svg-ring{cursor:pointer}'
  + '.co-graph .gx-svg-ring{font:600 calc(var(--u,.1)*12.5px) var(--face);fill:var(--ink);paint-order:stroke;stroke:var(--bg-2);stroke-width:calc(var(--u,.1)*3px)}'
  + '.co-graph .gx-svg-label{font:calc(var(--u,.1)*12.5px) var(--face);fill:var(--ink);paint-order:stroke;stroke:var(--bg-2);stroke-width:calc(var(--u,.1)*3px)}'
  + '.co-graph .gx-node:focus,.co-graph .gx-hub:focus{outline:none}.co-graph .gx-node:focus-visible path:last-of-type,.co-graph .gx-hub:focus-visible circle{stroke:var(--accent-hi);stroke-width:.6}'
  + '.co-graph-foot{display:flex;flex-wrap:wrap;gap:4px 16px;margin:8px 0 0;font-size:13px;color:var(--muted)}@media (max-width:760px){.co-graph{height:300px}}';
const key = () => { try { return localStorage.getItem('prv_api_key'); } catch (e) { return null; } };

export async function mount(host, cik, asOf) {
  if (!document.getElementById('co-graph-css')) { const st = document.createElement('style'); st.id = 'co-graph-css'; st.textContent = CSS; document.head.append(st); }
  const box = host.querySelector('.co-graph'), note = host.querySelector('.co-graph-note'), id = 'company:' + String(cik).padStart(10, '0');
  const q = new URLSearchParams({ node: id }); if (asOf) q.set('as_of', asOf);
  const k = key(), r = await fetch((k ? '/v1/graph/neighborhood?' : '/v1/public/graph/neighborhood?') + q, { headers: Object.assign({ Accept: 'application/json' }, k ? { 'X-API-Key': k } : {}) }).catch(() => null);
  const b = r && r.ok ? await r.json().catch(() => null) : null;
  if (!b || !(b.edges || []).length) {
    note.textContent = r && r.status === 403 ? 'Without a key the knowledge graph covers the showcase companies; a free key opens every company.' : b ? 'No connections are in the filings we hold for this company.' : 'The connections could not be loaded.';
    box.hidden = true; return;
  }
  // the same view as /graph/: families folded, one open at a time; a phone shows the families only
  const fans = !matchMedia('(max-width: 760px)').matches, full = new Set();
  let open = null, pos = {}, sc = null;
  const v = { nodes: b.nodes, edges: b.edges };
  const svg = await import('/graph/svg.js');
  const R = svg.mount(box, {
    kinds: KINDS,
    onPick: (n) => { if (n !== id) location.href = '/graph/?node=' + encodeURIComponent(n); },
    onHoverEdge: () => {},
    onFamily: (f) => { if (!fans) { location.href = '/graph/?node=' + encodeURIComponent(id) + '&open=' + f; return; } open = open === f ? null : f; draw(); }
  });
  const worker = new Worker('/graph/layout.worker.js');
  worker.onmessage = (m) => { pos = m.data.pos; R.positions(pos, m.data.done, m.data.sectors); };
  function draw() {
    sc = scene(v, { center: id, open, full, fans, cap: 20 }); open = sc.open;
    R.set(sc.nodes, sc.edges, pos, { center: id, totals: sc.totals, aggs: sc.aggs, open, rg: sc.rg, top: sc.top, all: { nodes: v.nodes.length, edges: v.edges.length } });
    R.select(id);
    worker.postMessage({ center: id, open, nodes: sc.aggs.map((a) => ({ id: a.id, agg: true, fam: a.fam, label: a.label }))
      .concat(sc.nodes.filter((n) => n.id !== id).map((n) => ({ id: n.id, label: n.label, fam: (sc.rg[n.id] || {}).ring, parent: (sc.rg[n.id] || {}).parent, order: sc.order[n.id] == null ? 999 : sc.order[n.id] }))) });
    const t = sc.totals[open];
    note.textContent = open && t && t.shown < t.total ? 'The first ' + t.shown + ' of ' + t.total + ' are drawn; the knowledge graph shows them all.' : b.truncated ? 'The largest connections are drawn; the knowledge graph and the API have the rest.' : '';
  }
  draw();
}
