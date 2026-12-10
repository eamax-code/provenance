/* The knowledge graph without WebGL (G-2): the same nodes, connections and layout drawn in SVG, seen from above and
   tilted a little so the strata still part (places low, people and funds high). Each node is a focusable button (Tab, then Enter to
   select it); a connection shows its filing on hover or focus. Drag to pan, wheel to zoom. */
import { SHAPE_D, FAMILY, RINGS } from '/graph/graph.js';
const NS = 'http://www.w3.org/2000/svg';
const mk = (t, a) => { const e = document.createElementNS(NS, t); for (const k in a) e.setAttribute(k, a[k]); return e; };

export function mount(host, o) {
  const css = getComputedStyle(document.documentElement), tok = (n) => css.getPropertyValue(n).trim();
  const svg = mk('svg', { class: 'gx-svg', role: 'group' });
  const gG = mk('g', { class: 'gx-rings' }), gE = mk('g', { class: 'gx-e' }), gR = mk('g', { class: 'gx-r' }), gN = mk('g', { class: 'gx-n' });
  svg.append(gG, gE, gR, gN); host.prepend(svg);
  let nodes = [], edges = [], pos = {}, totals = {}, sel = null, route = null, busy = new Set(), gEls = new Map(), lEls = [], ringInfo = {};
  const vb = { x: -60, y: -40, w: 120, h: 80 };
  const setVb = () => svg.setAttribute('viewBox', [vb.x, vb.y, vb.w, vb.h].join(' '));
  const xy = (id) => { const p = pos[id] || [0, 0, 0]; return [p[0], p[2] - p[1] * 0.3]; }; // from above, tilted a little so the strata still part
  const scale = (n) => Math.min(3, 1 + 0.28 * Math.sqrt(n.shown_edges || 0)) * 0.17;
  function draw() {
    const had = document.activeElement && document.activeElement.closest && document.activeElement.closest('.gx-node'), keep = had && had.dataset.id;
    const inRoute = (e) => route && route.edges.includes(e.id);
    lEls = [];
    gE.replaceChildren(...edges.filter((e) => !inRoute(e)).map((e) => {
      const f = FAMILY[e.kind] || 'rel', hot = e.source === sel || e.target === sel, v = (e.attrs || {}).value_usd;
      const l = line(e, hot ? tok('--ink') : f === 'gov' ? tok('--soft') : f === 'hold' || f === 'sub' ? tok('--slate') : tok('--mist'), f === 'hold' ? (v > 0 ? Math.max(0.12, Math.min(0.5, 0.12 + 0.06 * (Math.log10(v) - 6))) : 0.12) : f === 'gov' ? 0.14 : 0.1);
      if (f === 'hold') { l.setAttribute('stroke-dasharray', '0.01 0.9'); l.setAttribute('stroke-linecap', 'round'); }
      if (f === 'sub') l.setAttribute('stroke-dasharray', '0.3 0.5');
      if (route) l.setAttribute('opacity', '0.2');
      return l;
    }));
    gR.replaceChildren(...edges.filter(inRoute).map((e) => line(e, tok('--accent-hi'), 0.3)));
    gG.replaceChildren(...Object.entries(ringInfo).flatMap(([f, ri]) => {
      const cy = -ri.y * 0.3, t = mk('text', { x: f === 'place' ? 4 : ri.r + 1, y: cy, class: 'gx-svg-ring' }); const tt = totals[f]; t.textContent = RINGS[f].name + ' · ' + (tt && tt.shown < tt.total ? tt.shown + ' of ' + tt.total + ' shown' : ri.count);
      return f === 'place' ? [mk('line', { x1: -12, x2: 12, y1: cy, y2: cy, stroke: tok('--line'), 'stroke-width': 0.15, 'stroke-dasharray': '0.6 0.6' }), t] : [mk('circle', { cx: 0, cy, r: ri.r, fill: 'none', stroke: tok('--line'), 'stroke-width': 0.12 }), t];
    }));
    gEls = new Map();
    gN.replaceChildren(...nodes.map((n) => {
      const [x, y] = xy(n.id), d = o.kinds[n.kind] || o.kinds.org, s = scale(n);
      const g = mk('g', { 'data-id': n.id, class: 'gx-node' + (n.id === sel ? ' is-sel' : ''), transform: `translate(${x} ${y})`, tabindex: '0', role: 'button', 'aria-label': n.label + ', ' + d.name.toLowerCase() + ', ' + (n.shown_edges || 0) + ' connections shown' });
      if (n.id === sel) g.append(mk('circle', { r: s * 13, fill: 'none', stroke: tok('--accent-hi'), 'stroke-width': 0.35 }));
      if (route && !route.nodes.includes(n.id)) g.setAttribute('opacity', '0.2');
      const p = mk('path', { d: SHAPE_D[d.shape], transform: `scale(${s})`, fill: d.shape === 'ring' ? 'none' : tok(d.tint) });
      if (d.shape === 'ring') { p.setAttribute('stroke', tok(d.tint)); p.setAttribute('stroke-width', 3.4); }
      g.append(p);
      const t = mk('text', { y: s * 10 + 2.4, 'text-anchor': 'middle', class: 'gx-svg-label' }); t.textContent = n.label + (busy.has(n.id) ? ' · loading…' : '');
      if (n.id === sel || (n.shown_edges || 0) >= 3 || busy.has(n.id) || (route && route.nodes.includes(n.id))) g.append(t);
      gEls.set(n.id, g);
      g.addEventListener('click', () => o.onPick(n.id));
      g.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); o.onPick(n.id); } });
      return g;
    }));
    if (keep) { const f = [...gN.children].find((g) => g.dataset.id === keep); if (f) f.focus({ preventScroll: true }); }
  }
  // the layout moving: the same elements move, nothing is rebuilt, so focus and reading stay put
  function move() {
    for (const [id, g] of gEls) { const [x, y] = xy(id); g.setAttribute('transform', `translate(${x} ${y})`); }
    for (const [e, l] of lEls) { const [x1, y1] = xy(e.source), [x2, y2] = xy(e.target); l.setAttribute('x1', x1); l.setAttribute('y1', y1); l.setAttribute('x2', x2); l.setAttribute('y2', y2); }
  }
  function line(e, color, w) {
    const [x1, y1] = xy(e.source), [x2, y2] = xy(e.target);
    const l = mk('line', { x1, y1, x2, y2, stroke: color, 'stroke-width': w, tabindex: '-1' }); lEls.push([e, l]);
    const tip = (ev) => { const r = host.getBoundingClientRect(); o.onHoverEdge(e, ev.clientX - r.left, ev.clientY - r.top); };
    l.addEventListener('pointerenter', tip); l.addEventListener('pointermove', tip); l.addEventListener('pointerleave', () => o.onHoverEdge(null));
    return l;
  }
  // pan and zoom
  let drag = null;
  svg.addEventListener('pointerdown', (e) => { if (e.target.closest('.gx-node')) return; drag = [e.clientX, e.clientY]; svg.setPointerCapture(e.pointerId); });
  svg.addEventListener('pointermove', (e) => { if (!drag) return; const k = vb.w / svg.clientWidth; vb.x -= (e.clientX - drag[0]) * k; vb.y -= (e.clientY - drag[1]) * k; drag = [e.clientX, e.clientY]; setVb(); });
  svg.addEventListener('pointerup', () => { drag = null; });
  svg.addEventListener('wheel', (e) => { e.preventDefault(); const f = e.deltaY > 0 ? 1.12 : 0.89, cx = vb.x + vb.w / 2, cy = vb.y + vb.h / 2; vb.w *= f; vb.h *= f; vb.x = cx - vb.w / 2; vb.y = cy - vb.h / 2; setVb(); }, { passive: false });
  const fit = () => { const w = host.clientWidth || 800, h = host.clientHeight || 500; vb.h = vb.w * h / w; vb.x = -vb.w / 2; vb.y = -vb.h / 2; setVb(); };
  const fitAll = () => { let m = 8; for (const id in pos) { const [x, y] = xy(id); m = Math.max(m, Math.abs(x), Math.abs(y)); } const w = host.clientWidth || 800, h = host.clientHeight || 500; vb.w = Math.max(2 * m / 0.7, 2 * m / 0.7 * w / h); fit(); };
  new ResizeObserver(fit).observe(host); fit();
  return {
    set(ns, es, p, meta) { nodes = ns; edges = es; if (meta) totals = meta.totals || {}; pos = Object.assign({}, pos, p); svg.setAttribute('aria-label', 'Graph of ' + ns.length + ' nodes and ' + es.length + ' connections; the list view has the same as tables'); draw(); },
    positions(p, done, rg) { pos = Object.assign({}, pos, p); if (rg && JSON.stringify(rg) !== JSON.stringify(ringInfo)) { ringInfo = rg; draw(); fitAll(); } else if (gEls.size) move(); else draw(); },
    select(id) { sel = id; draw(); },
    route(r) { route = r; draw(); },
    busy(id, on) { on ? busy.add(id) : busy.delete(id); draw(); },
    pause() {}, resume() {}
  };
}
