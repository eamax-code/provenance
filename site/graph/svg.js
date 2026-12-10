/* The knowledge graph without WebGL (G-2): the same families, members, connections and layout as the three.js view,
   drawn in SVG from straight above. Each family is one ring, a button (Tab, then Enter opens it, again folds it);
   each node is a focusable button (Enter selects it); a connection is a faint arc through its family's ring and shows
   its filing on hover. Labels have the same budget as the 3D view. Drag to pan, wheel to zoom. */
import { SHAPE_D, FAMILY, RINGS } from '/graph/graph.js';
const NS = 'http://www.w3.org/2000/svg';
const mk = (t, a) => { const e = document.createElementNS(NS, t); for (const k in a) e.setAttribute(k, a[k]); return e; };

export function mount(host, o) {
  const css = getComputedStyle(document.documentElement), tok = (n) => css.getPropertyValue(n).trim();
  const svg = mk('svg', { class: 'gx-svg', role: 'group' });
  const gH = mk('g', { class: 'gx-hubs' }), gE = mk('g', { class: 'gx-e' }), gR = mk('g', { class: 'gx-r' }), gN = mk('g', { class: 'gx-n' }), gT = mk('g', { class: 'gx-t', 'aria-hidden': 'true' });
  svg.append(gH, gE, gR, gN, gT); host.prepend(svg); // the names (gT) on top of every shape
  let nodes = [], edges = [], aggs = [], pos = {}, sectors = {}, sel = null, route = null, busy = new Set(), gEls = new Map(), center = null, totals = {}, open = null, rg = {}, top = new Set();
  const vb = { x: -60, y: -40, w: 120, h: 80 };
  // text and strokes are sized in screen pixels whatever the zoom: --u is user units per pixel
  const setVb = () => { svg.setAttribute('viewBox', [vb.x, vb.y, vb.w, vb.h].join(' ')); svg.style.setProperty('--u', String(vb.w / (svg.clientWidth || 800))); };
  const xy = (id) => { const p = pos[id] || [0, 0, 0]; return [p[0], p[2]]; };
  const scale = (n) => (n.id === center ? 1.7 : 0.75 + 0.1 * Math.min(4, Math.sqrt(n.shown_edges || 0))) * 0.11; // in step with the three.js view's sizes
  const hubR = (a) => Math.min(3.2, 0.9 + 0.28 * Math.sqrt(a.count)), hubK = (a) => (open && a.fam !== open ? 0.8 : 1);
  // a family's name: just outside its hub, or on the open family's header; a point beyond the centre's ray
  const famAt = (a) => { const [x, y] = xy(a.id), r = Math.hypot(x, y) || 1, k = a.fam === open ? 1 : (r + hubR(a) * hubK(a) + 1.2) / r; return [x * k, y * k]; };
  // an arc's bend, as in the 3D view: through the family's ring for a tie to the centre, else away from the centre
  function ctrl(a, b) {
    const other = a === center ? b : b === center ? a : null, f = other && (rg[other] || {}).ring;
    if (f && pos['fam:' + f]) return xy('fam:' + f);
    const [x1, y1] = xy(a), [x2, y2] = xy(b), mx = (x1 + x2) / 2, my = (y1 + y2) / 2, len = Math.hypot(x2 - x1, y2 - y1), m = Math.hypot(mx, my) || 1;
    return [mx + mx / m * len * 0.25, my + my / m * len * 0.25];
  }
  const d = (e) => { const [x1, y1] = xy(e.source), [x2, y2] = xy(e.target), [cx, cy] = ctrl(e.source, e.target); return `M${x1} ${y1}Q${cx} ${cy} ${x2} ${y2}`; };
  // a name set along the ray from the centre, beyond its point (k = 1) or before it (k = -1)
  const label = (x, y, text, cls, k, gap) => { const r = Math.hypot(x, y) || 1, ux = k * x / r, uy = k * y / r, v = Math.abs(uy) > 0.85; const t = mk('text', { x: x + ux * gap, y: y + uy * gap + (v ? (uy > 0 ? 1.2 : -0.3) : 0.45), class: cls || 'gx-svg-label', 'text-anchor': v ? 'middle' : ux < 0 ? 'end' : 'start' }); t.textContent = text; return t; };
  function draw() {
    const had = document.activeElement && document.activeElement.closest && document.activeElement.closest('.gx-node,.gx-hub'), keep = had && (had.dataset.id || had.dataset.fam);
    const inRoute = (e) => route && route.edges.includes(e.id);
    // the families: a faint spoke to each, a ring (a button) with tiny marks of its first members inside, its name and
    // count outside it; the open one only an outline, its sector's header, with its name inside
    const famText = [];
    gH.replaceChildren(...aggs.flatMap((a) => {
      const [x, y] = xy(a.id), t = totals[a.fam], isOpen = a.fam === open, s = sectors[a.fam] || {}, r = (isOpen ? 1.1 : hubR(a)) * hubK(a);
      const g = mk('g', { class: 'gx-hub' + (isOpen ? ' is-open' : ''), 'data-fam': a.fam, 'data-a0': s.a0, 'data-a1': s.a1, tabindex: '0', role: 'button', 'aria-expanded': String(isOpen), 'aria-label': (isOpen ? 'Fold ' : 'Open ') + RINGS[a.fam].name + ', ' + a.count });
      const tint = tok((o.kinds[a.kind] || o.kinds.org).tint);
      g.append(mk('circle', { cx: x, cy: y, r, fill: tint, 'fill-opacity': isOpen ? 0 : 0.14, stroke: isOpen ? tok('--ink') : tint, 'stroke-width': isOpen ? 0.3 : 0.25 }));
      const m = isOpen ? 0 : (a.marks || []).length;
      for (let i = 0; i < m; i++) { const k = o.kinds[a.marks[i]] || o.kinds.org, q = r * 0.62 * Math.sqrt((i + 0.5) / m), u = i * 2.39996, sc = r * 0.011; const p = mk('path', { d: SHAPE_D[k.shape], transform: `translate(${x + Math.cos(u) * q} ${y + Math.sin(u) * q}) scale(${sc})`, fill: k.shape === 'ring' ? 'none' : tok(k.tint) }); if (k.shape === 'ring') { p.setAttribute('stroke', tok(k.tint)); p.setAttribute('stroke-width', 3.4); } g.append(p); }
      const [lx, ly] = famAt(a), text = RINGS[a.fam].name + ' · ' + (isOpen && t && t.shown < t.total ? t.shown + ' of ' + t.total + ' shown' : a.count);
      if (isOpen) { const q = Math.hypot(x, y) || 1, tt = mk('text', { x: x + y / q * 2.2, y: y - x / q * 2.2 + 0.45, 'text-anchor': 'middle', class: 'gx-svg-ring' }); tt.textContent = text; famText.push(tt); } // the header's name beside its ring, across the ray
      else { const tt = label(lx, ly, text, 'gx-svg-ring', 1, 0.9); tt.dataset.under = [x, y + r + 2.2]; famText.push(tt); }
      const go = () => o.onFamily(a.fam); famText[famText.length - 1].addEventListener('click', go); // its name opens it too
      g.addEventListener('click', go); g.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } else if (e.key === 'Escape' && isOpen) { e.preventDefault(); go(); } });
      return [mk('line', { x1: 0, y1: 0, x2: x, y2: y, stroke: tok('--line'), 'stroke-width': 0.12 }), g];
    }));
    gE.replaceChildren(...edges.filter((e) => !inRoute(e)).map((e) => {
      const f = FAMILY[e.kind] || 'rel', hot = sel && sel !== center && (e.source === sel || e.target === sel);
      const p = path(e, hot ? tok('--ink') : f === 'gov' ? tok('--soft') : f === 'sub' ? tok('--slate') : tok('--mist'), hot ? 0.2 : 0.12);
      if (!hot) p.setAttribute('stroke-opacity', '0.35');
      if (f === 'hold') { p.setAttribute('stroke-dasharray', '0.05 0.6'); p.setAttribute('stroke-linecap', 'round'); }
      if (f === 'sub') p.setAttribute('stroke-dasharray', '0.3 0.5');
      if (route) p.setAttribute('opacity', '0.2');
      return p;
    }));
    gR.replaceChildren(...edges.filter(inRoute).map((e) => path(e, tok('--accent-hi'), 0.3)));
    gEls = new Map();
    const named = new Set([center, sel, ...top, ...busy, ...(route ? route.nodes : [])]), nodeText = [];
    gN.replaceChildren(...nodes.map((n) => {
      const [x, y] = xy(n.id), k = o.kinds[n.kind] || o.kinds.org, s = scale(n);
      const g = mk('g', { 'data-id': n.id, 'data-fam': (rg[n.id] || {}).ring || '', class: 'gx-node' + (n.id === sel ? ' is-sel' : ''), transform: `translate(${x} ${y})`, tabindex: '0', role: 'button', 'aria-label': n.label + ', ' + k.name.toLowerCase() + ', ' + (n.shown_edges || 0) + ' connections shown' });
      if (n.id === sel) g.append(mk('circle', { r: s * 13, fill: 'none', stroke: tok('--accent-hi'), 'stroke-width': 0.35 }));
      if (route && !route.nodes.includes(n.id)) g.setAttribute('opacity', '0.2');
      const p = mk('path', { d: SHAPE_D[k.shape], transform: `scale(${s})`, fill: k.shape === 'ring' ? 'none' : tok(k.tint) });
      if (k.shape === 'ring') { p.setAttribute('stroke', tok(k.tint)); p.setAttribute('stroke-width', 3.4); }
      g.append(p);
      // a name beside its node, on the side away from the centre; the centre's under it
      if (named.has(n.id)) { const t = n.id === center ? mk('text', { x, y: y + s * 10 + 2.4, 'text-anchor': 'middle', class: 'gx-svg-label' }) : label(x, y, '', 'gx-svg-label', 1, s * 10 + 0.8); t.dataset.for = n.id; t.textContent = (n.id === sel || n.label.length <= 26 ? n.label : n.label.slice(0, 24).trimEnd() + '…') + (busy.has(n.id) ? ' · loading…' : ''); nodeText.push(t); }
      gEls.set(n.id, g);
      g.addEventListener('click', () => o.onPick(n.id));
      g.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); o.onPick(n.id); } });
      return g;
    }));
    // a label that would sit on another is not drawn: the centre's and the families' first, then the rest in order
    const first = nodeText.filter((t) => t.dataset.for === center || t.dataset.for === sel), rest = nodeText.filter((t) => !first.includes(t));
    gT.replaceChildren(...first, ...famText, ...rest);
    // the key floats over the graph: nothing is set under it, and a family's name that would be moves under its ring
    const k = host.querySelector('.gx-keyfloat'), m = svg.getScreenCTM(), boxes = [];
    if (k && m) { const inv = m.inverse(), q = k.getBoundingClientRect(), a = new DOMPoint(q.left, q.top).matrixTransform(inv), b = new DOMPoint(q.right, q.bottom).matrixTransform(inv); boxes.push([a.x, a.y, b.x, b.y]); }
    const hit = (r) => boxes.some((o2) => r[0] < o2[2] && r[2] > o2[0] && r[1] < o2[3] && r[3] > o2[1]);
    for (const t of gT.children) {
      let b = t.getBBox(), r = [b.x, b.y, b.x + b.width, b.y + b.height];
      if (t.dataset.under && hit(r)) { const [ux, uy] = t.dataset.under.split(',').map(Number); t.setAttribute('x', ux); t.setAttribute('y', uy); t.setAttribute('text-anchor', 'middle'); b = t.getBBox(); r = [b.x, b.y, b.x + b.width, b.y + b.height]; }
      if (rest.includes(t) && hit(r)) t.setAttribute('visibility', 'hidden'); else boxes.push(r);
    }
    if (keep) { const f = svg.querySelector(`[data-id="${CSS.escape(keep)}"],[data-fam="${CSS.escape(keep)}"]`); if (f) f.focus({ preventScroll: true }); }
  }
  function path(e, color, w) {
    const p = mk('path', { d: d(e), fill: 'none', stroke: color, 'stroke-width': w, tabindex: '-1' });
    const tip = (ev) => { const r = host.getBoundingClientRect(); o.onHoverEdge(e, ev.clientX - r.left, ev.clientY - r.top); };
    p.addEventListener('pointerenter', tip); p.addEventListener('pointermove', tip); p.addEventListener('pointerleave', () => o.onHoverEdge(null));
    return p;
  }
  // pan and zoom
  let drag = null;
  svg.addEventListener('pointerdown', (e) => { if (e.target.closest('.gx-node,.gx-hub')) return; drag = [e.clientX, e.clientY]; svg.setPointerCapture(e.pointerId); });
  svg.addEventListener('pointermove', (e) => { if (!drag) return; const k = vb.w / svg.clientWidth; vb.x -= (e.clientX - drag[0]) * k; vb.y -= (e.clientY - drag[1]) * k; drag = [e.clientX, e.clientY]; setVb(); });
  svg.addEventListener('pointerup', () => { drag = null; });
  svg.addEventListener('wheel', (e) => { e.preventDefault(); const f = e.deltaY > 0 ? 1.12 : 0.89, cx = vb.x + vb.w / 2, cy = vb.y + vb.h / 2; vb.w *= f; vb.h *= f; vb.x = cx - vb.w / 2; vb.y = cy - vb.h / 2; setVb(); }, { passive: false });
  const fit = () => { const w = host.clientWidth || 800, h = host.clientHeight || 500; vb.h = vb.w * h / w; vb.x = -vb.w / 2; vb.y = -vb.h / 2; setVb(); };
  // what is drawn and the families' names to 80% of the shorter side, with room beyond the open family's arcs
  // what is drawn and the families' names to 80%: a name keeps its width in pixels, so across, the graph gets what the
  // widest name on each side leaves of the 80%
  const fitAll = () => {
    let mx = 4, my = 4; const lab = [0, 0], w = host.clientWidth || 800, h = host.clientHeight || 500;
    for (const id in pos) { const [x, y] = xy(id), k = id !== center && (rg[id] || {}).ring === open ? 3 : 0, r = Math.hypot(x, y) || 1; mx = Math.max(mx, Math.abs(x) * (r + k) / r); my = Math.max(my, Math.abs(y) * (r + k) / r); }
    for (const a of aggs) { const [x, y] = famAt(a); mx = Math.max(mx, Math.abs(x)); my = Math.max(my, Math.abs(y)); if (a.fam !== open && Math.abs(y) < 0.85 * Math.hypot(x, y)) lab[x < 0 ? 0 : 1] = Math.max(lab[x < 0 ? 0 : 1], (RINGS[a.fam].name.length + 5) * 7.2 * 2 / w); }
    const hx = mx / Math.max(0.4, 0.8 - (lab[0] + lab[1]) / 2), hy = my / 0.8; vb.w = Math.max(2 * hx, 2 * hy * w / h); fit();
  };
  new ResizeObserver(fit).observe(host); fit();
  return {
    set(ns, es, p, meta) {
      nodes = ns; edges = es; pos = Object.assign({}, pos, p);
      if (meta) { center = meta.center; totals = meta.totals || {}; aggs = meta.aggs || []; open = meta.open; rg = meta.rg || {}; top = new Set(meta.top || []); }
      const all = (meta && meta.all) || { nodes: ns.length, edges: es.length }, pl = (k, w) => k + ' ' + w + (k === 1 ? '' : 's');
      svg.setAttribute('aria-label', 'Graph of ' + pl(all.nodes, 'node') + ' and ' + pl(all.edges, 'connection') + ', by family. Drawn now: ' + pl(ns.length, 'node') + (open ? ', with ' + RINGS[open].name + ' open' : ' and the families folded') + '; the list view has everything as tables');
      draw();
    },
    positions(p, done, sc) { pos = Object.assign({}, p); if (sc) sectors = sc; fitAll(); draw(); },
    select(id) { sel = id; draw(); },
    route(r) { route = r; draw(); },
    busy(id, on) { on ? busy.add(id) : busy.delete(id); draw(); },
    pause() {}, resume() {}
  };
}
