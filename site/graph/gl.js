/* The knowledge graph in three.js (G-2), loaded on /graph/ only, where WebGL works. An orrery of relations: the
   centre, its families on rings (board and officers, holders, subsidiaries, securities and listings), places on a
   faint floor grid below, two steps out hanging off the rings. Each kind is a shape; each family its own line
   (solid roles, beads for holdings sized by the value as filed, dotted subsidiaries), so nothing depends on colour.
   The selection accent (--accent-hi) is only the selection's halo and a route; the marker stays the highlight (Trace). Frames are drawn while
   something moves (the layout, the camera, a slow idle drift that stops for good at the first touch, a route's
   pulse) and never while the tab is hidden or the list view is open; reduced motion has no drift, tween or pulse.
   Keyboard on the canvas: arrows turn, + and - zoom, [ and ] step the selection. */
import * as THREE from '/vendor/three/0.187.0/three.module.js';
import { FAMILY, RINGS } from '/graph/graph.js';

const GEOM = {
  cube: () => new THREE.BoxGeometry(1.5, 1.5, 1.5),
  sphere: () => new THREE.SphereGeometry(0.9, 20, 14),
  octahedron: () => new THREE.OctahedronGeometry(1.15),
  coin: () => new THREE.CylinderGeometry(1, 1, 0.3, 28),
  pin: () => new THREE.ConeGeometry(0.8, 1.8, 16).rotateX(Math.PI),
  ring: () => new THREE.TorusGeometry(0.8, 0.24, 10, 30),
  hexagon: () => new THREE.CylinderGeometry(0.95, 0.95, 0.7, 6)
};
const FLOOR = -11;

export function mount(host, o) {
  const css = getComputedStyle(document.documentElement), tok = (n) => new THREE.Color(css.getPropertyValue(n).trim() || '#888');
  const compact = matchMedia('(max-width: 860px)').matches;
  const canvas = document.createElement('canvas');
  canvas.className = 'gx-gl'; canvas.tabIndex = 0; canvas.setAttribute('role', 'img');
  host.prepend(canvas);
  const gl = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'low-power' });
  gl.setPixelRatio(Math.min(2, devicePixelRatio || 1));
  const BG = tok('--bg-2'), scene = new THREE.Scene(); scene.background = BG; scene.fog = new THREE.Fog(BG, 60, 160);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x3a4652, 1.7));
  const sun = new THREE.DirectionalLight(0xffffff, 1.1); sun.position.set(30, 60, 40); scene.add(sun);
  const cam = new THREE.PerspectiveCamera(42, 1, 0.5, 2000);
  const view = { r: 70, theta: 0.6, phi: 0.88, tr: 70, tt: 0.6, tp: 0.88, ly: -2, tly: -2, ox: 0, oy: 0 };
  const world = new THREE.Group(); scene.add(world);
  const C = { mist: tok('--mist'), soft: tok('--soft'), slate: tok('--slate'), line: tok('--line'), marker: tok('--accent-hi') };
  const mats = {
    gov: new THREE.LineBasicMaterial({ color: C.soft, transparent: true, opacity: 0.85 }),
    sub: new THREE.LineDashedMaterial({ color: C.slate, dashSize: 0.25, gapSize: 0.55, transparent: true, opacity: 0.85 }),
    thin: new THREE.LineBasicMaterial({ color: C.mist, transparent: true, opacity: 0.85 }),
    hot: new THREE.LineBasicMaterial({ color: tok('--ink') }),
    route: new THREE.LineBasicMaterial({ color: C.marker }),
    ring: new THREE.LineBasicMaterial({ color: C.line, transparent: true, opacity: 0.9 }),
    bead: new THREE.MeshLambertMaterial({ color: C.mist })
  };
  const grid = new THREE.GridHelper(80, 20, C.line, C.line); grid.position.y = FLOOR - 0.9; grid.material.transparent = true; grid.material.opacity = 0.35; world.add(grid);
  const halo = new THREE.Mesh(new THREE.RingGeometry(1, 1.22, 48), new THREE.MeshBasicMaterial({ color: C.marker, transparent: true, opacity: 0.75, side: THREE.DoubleSide, depthTest: false }));
  halo.renderOrder = 5; halo.visible = false; world.add(halo);
  const pulse = new THREE.Mesh(new THREE.SphereGeometry(0.45, 16, 12), new THREE.MeshBasicMaterial({ color: C.marker })); pulse.visible = false; world.add(pulse);

  let nodes = [], edges = [], cur = {}, target = {}, ringInfo = {}, meshes = [], lines = {}, beads = null, beadEdge = [], ringObjs = [];
  let sel = null, route = null, hover = null, busyIds = new Set(), live = true, moving = true, userMoved = false, interacted = false, center = null, totals = {};
  const byKey = new Map();
  const scale = (n) => Math.min(2.8, 0.85 + 0.24 * Math.sqrt(n.shown_edges || 0));
  const fam = (e) => FAMILY[e.kind] || 'rel';
  const onRoute = (e) => !!(route && route.edges && route.edges.includes(e.id));

  function build() {
    for (const m of meshes) { world.remove(m); m.geometry.dispose(); m.material.dispose(); }
    meshes = []; byKey.clear();
    const kinds = {}; for (const n of nodes) (kinds[n.kind] = kinds[n.kind] || []).push(n);
    for (const [k, list] of Object.entries(kinds)) {
      const d = o.kinds[k] || o.kinds.org;
      const m = new THREE.InstancedMesh(GEOM[d.shape](), new THREE.MeshLambertMaterial({ color: 0xffffff }), list.length);
      m.userData = { kind: k, list, tint: tok(d.tint) };
      list.forEach((n, i) => { byKey.set(k + ':' + i, n); m.setColorAt(i, m.userData.tint); });
      world.add(m); meshes.push(m);
    }
    for (const l of Object.values(lines)) { world.remove(l); l.geometry.dispose(); }
    lines = {};
    for (const k of ['gov', 'sub', 'thin', 'hot', 'route']) { lines[k] = new THREE.LineSegments(new THREE.BufferGeometry(), mats[k]); world.add(lines[k]); }
    if (beads) { world.remove(beads); beads.geometry.dispose(); beads = null; }
  }
  const at = (id) => cur[id] || target[id] || [0, 0, 0];
  const M = new THREE.Matrix4(), Q = new THREE.Quaternion(), V = new THREE.Vector3(), SC = new THREE.Vector3(), A = new THREE.Vector3(), B = new THREE.Vector3();
  function place() {
    const dimming = !!route, keep = new Set(route ? route.nodes : []), col = new THREE.Color();
    for (const m of meshes) {
      m.userData.list.forEach((n, i) => {
        const p = at(n.id), s = scale(n); M.compose(V.set(p[0], p[1], p[2]), Q, SC.set(s, s, s)); m.setMatrixAt(i, M);
        m.setColorAt(i, dimming && !keep.has(n.id) ? col.copy(m.userData.tint).lerp(BG, 0.8) : m.userData.tint);
      });
      m.instanceMatrix.needsUpdate = true; if (m.instanceColor) m.instanceColor.needsUpdate = true; m.computeBoundingSphere();
    }
    // lines by family; the selected node's in ink; a route in the marker; everything off a route faint
    const lists = { gov: [], sub: [], thin: [], hot: [], route: [] }, holds = [];
    for (const e of edges) {
      if (onRoute(e)) lists.route.push(e);
      else if (fam(e) === 'hold') holds.push(e);
      else if (!dimming && (e.source === sel || e.target === sel)) lists.hot.push(e);
      else (lists[fam(e)] || lists.thin).push(e);
    }
    for (const k of Object.keys(lists)) {
      const list = lists[k], a = new Float32Array(list.length * 6);
      list.forEach((e, i) => { a.set(at(e.source), i * 6); a.set(at(e.target), i * 6 + 3); });
      const g = lines[k].geometry; g.setAttribute('position', new THREE.BufferAttribute(a, 3)); g.computeBoundingSphere();
      if (k === 'sub') lines[k].computeLineDistances();
      lines[k].userData.list = list;
    }
    for (const k of ['gov', 'sub', 'thin']) mats[k].opacity = dimming ? 0.18 : 0.85;
    // holdings as beads, each bead's size from the value as filed (log scale), spaced along the line
    const spots = []; beadEdge = [];
    for (const e of holds) {
      const v = (e.attrs || {}).value_usd, r = v > 0 ? Math.max(0.14, Math.min(0.55, 0.14 + 0.07 * (Math.log10(v) - 6))) : 0.14;
      A.fromArray(at(e.source)); B.fromArray(at(e.target)); const n = Math.max(2, Math.min(8, Math.floor(A.distanceTo(B) / 3)));
      for (let j = 1; j < n; j++) spots.push([A.clone().lerp(B, j / n), r, e]);
    }
    if (!beads || beads.instanceMatrix.count < spots.length) { if (beads) { world.remove(beads); beads.geometry.dispose(); } beads = new THREE.InstancedMesh(new THREE.SphereGeometry(1, 10, 8), mats.bead, spots.length + 64); world.add(beads); }
    beads.count = spots.length; mats.bead.transparent = dimming; mats.bead.opacity = dimming ? 0.2 : 1;
    spots.forEach(([p, r, e], i) => { M.compose(p, Q, SC.set(r, r, r)); beads.setMatrixAt(i, M); beadEdge[i] = e; });
    beads.instanceMatrix.needsUpdate = true; beads.computeBoundingSphere();
    // the selection's halo, facing the camera
    const sn = nodes.find((n) => n.id === sel);
    halo.visible = !!sn;
    if (sn) { const p = at(sn.id), s = scale(sn) * 1.35; halo.position.set(p[0], p[1], p[2]); halo.scale.set(s, s, s); halo.quaternion.copy(cam.quaternion); }
  }
  function drawRings() {
    for (const r of ringObjs) { world.remove(r); r.geometry.dispose(); }
    ringObjs = [];
    for (const [f, ri] of Object.entries(ringInfo)) {
      if (f === 'place' || !ri.r) continue;
      const pts = []; for (let i = 0; i <= 96; i++) { const a = i / 96 * Math.PI * 2; pts.push(new THREE.Vector3(Math.cos(a) * ri.r, ri.y, Math.sin(a) * ri.r)); }
      const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), mats.ring); world.add(l); ringObjs.push(l);
    }
  }

  /* labels: placed in order of priority, skipped where they would overlap, fading with distance */
  const labels = new Map(), ringLabels = new Map();
  const short = (t, full) => full || t.length <= 26 ? t : t.slice(0, 24).trimEnd() + '…';
  function paintLabels() {
    const w = canvas.clientWidth, h = canvas.clientHeight, placed = [], want = new Map();
    // the key's box is taken: no label is placed under it
    const key = host.querySelector('.gx-keyfloat'), cr = canvas.getBoundingClientRect();
    if (key) { const k = key.getBoundingClientRect(); placed.push([k.left - cr.left - 4, k.top - cr.top - 4, k.right - cr.left + 4, k.bottom - cr.top + 4]); }
    // the centre's name is reserved next: ring labels and other names make way for it, never the reverse
    const cn = center && nodes.find((x) => x.id === center);
    if (cn) { const p = at(center); V.set(p[0], p[1], p[2]).project(cam); if (V.z < 1) { const x = (V.x + 1) / 2 * w, y = (1 - V.y) / 2 * h; placed.push([x + 6, y + 4, x + 16 + short(cn.label, center === sel).length * 6.6, y + 22]); } }
    for (const [f, ri] of Object.entries(ringInfo)) {
      let span = ringLabels.get(f); if (!span) { span = document.createElement('span'); span.className = 'gx-ring-label'; ringLabels.set(f, span); o.labels.append(span); }
      let best = null;
      for (let i = 0; i < 24; i++) { const a = i / 24 * Math.PI * 2; V.set(Math.cos(a) * ri.r, f === 'place' ? FLOOR - 0.9 : ri.y, Math.sin(a) * ri.r).project(cam); if (V.z < 1 && (!best || V.x > best[0])) best = [V.x, V.y]; }
      const t = totals[f], text = RINGS[f].name + ' · ' + (t && t.shown < t.total ? t.shown + ' of ' + t.total + ' shown' : ri.count);
      if (span.dataset.text !== text) {
        span.dataset.text = text; span.replaceChildren(text);
        if (t && t.shown < t.total) { const b = document.createElement('button'); b.type = 'button'; b.className = 'gx-ring-all'; b.textContent = 'show all'; b.addEventListener('click', () => o.onShowAll(f)); span.append(' · ', b); }
      }
      span.hidden = !best;
      if (best) {
        const tw = span.textContent.length * 6.6 + 10, x = Math.min((best[0] + 1) / 2 * w + 8, w - tw - 4); let y = (1 - best[1]) / 2 * h - 9;
        const hit = () => placed.some((b) => x < b[2] && x + tw > b[0] && y < b[3] && y + 18 > b[1]);
        for (let k = 0; k < 12 && hit(); k++) y += 17; // a name that would sit on another steps down, clear of it
        span.style.transform = 'translate(' + Math.round(x) + 'px,' + Math.round(y) + 'px)'; placed.push([x, y, x + tw, y + 18]);
      }
    }
    for (const [f, span] of ringLabels) if (!ringInfo[f]) { span.remove(); ringLabels.delete(f); }
    const order = [center, sel, hover && hover.id, ...(route ? route.nodes : []), ...busyIds];
    if (!compact) nodes.slice().sort((a, b) => (b.shown_edges || 0) - (a.shown_edges || 0) || a.label.localeCompare(b.label)).forEach((n) => order.push(n.id));
    const near = view.r * 0.6, far = view.r * 1.5;
    for (const id of order) {
      if (!id || want.has(id)) continue;
      const n = nodes.find((x) => x.id === id); if (!n) continue;
      const p = at(id), d = cam.position.distanceTo(V.set(p[0], p[1], p[2])); V.project(cam); if (V.z > 1) continue;
      const x = (V.x + 1) / 2 * w, y = (1 - V.y) / 2 * h, full = id === sel || (hover && hover.id === id) || busyIds.has(id);
      const text = short(n.label, full) + (busyIds.has(id) ? ' · loading…' : ''), box = [x + 6, y + 4, x + 16 + text.length * 6.6, y + 22];
      const must = full || id === center || (route && route.nodes.includes(id));
      if (!must && placed.some((b) => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) continue;
      placed.push(box);
      want.set(id, [x, y, text, must ? 1 : route ? 0.3 : Math.max(0.4, Math.min(1, 1.3 - (d - near) / (far - near)))]);
    }
    for (const [id, span] of labels) if (!want.has(id)) { span.remove(); labels.delete(id); }
    for (const [id, [x, y, text, op]] of want) {
      let span = labels.get(id); if (!span) { span = document.createElement('span'); labels.set(id, span); o.labels.append(span); }
      span.textContent = text; span.className = 'gx-label' + (id === sel ? ' is-sel' : ''); span.style.opacity = op;
      span.style.transform = 'translate(' + Math.round(x) + 'px,' + Math.round(y) + 'px)';
    }
  }

  /* the camera: fitted so the graph fills about 70% of the canvas, unless the reader has moved it */
  function fit() {
    const pts = Object.values(target); if (!pts.length) return;
    let lo = Infinity, hi = -Infinity; for (const t of pts) { lo = Math.min(lo, t[1]); hi = Math.max(hi, t[1]); }
    view.tly = (lo + hi) / 2; const saveLy = view.ly; view.ly = view.tly; // aim at the graph's middle, top to floor
    const save = view.r; let d = 60;
    cam.clearViewOffset(); let cx = 0, cy = 0;
    for (let k = 0; k < 3; k++) {
      view.r = d; camera(); cam.updateMatrixWorld(); let x0 = 1, x1 = -1, y0 = 1, y1 = -1;
      for (const t of pts) { V.set(t[0], t[1], t[2]).project(cam); x0 = Math.min(x0, V.x); x1 = Math.max(x1, V.x); y0 = Math.min(y0, V.y); y1 = Math.max(y1, V.y); }
      const e = Math.max(0.05, (x1 - x0) / 2, (y1 - y0) / 2); cx = (x0 + x1) / 2 / e; cy = (y0 + y1) / 2 / e;
      d = Math.min(400, Math.max(14, d * e / 0.7));
    }
    view.ox = -cx * 0.7; view.oy = -cy * 0.7; // the box's centre, in screen halves at the fitted distance: the view shifts to centre it
    view.r = save; view.ly = saveLy; view.tr = d; scene.fog.near = d * 0.85; scene.fog.far = d * 2.4;
  }
  function camera() {
    cam.position.set(view.r * Math.sin(view.phi) * Math.sin(view.theta), view.r * Math.cos(view.phi) + view.ly, view.r * Math.sin(view.phi) * Math.cos(view.theta));
    cam.lookAt(0, view.ly, 0);
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (w && h && (view.ox || view.oy)) cam.setViewOffset(w, h, -view.ox * w / 2, view.oy * h / 2, w, h); else cam.clearViewOffset();
  }
  function resize() {
    const w = host.clientWidth, h = host.clientHeight; if (!w || !h) return;
    gl.setSize(w, h, false); canvas.style.width = w + 'px'; canvas.style.height = h + 'px'; cam.aspect = w / h; cam.updateProjectionMatrix();
    if (!userMoved) fit(); kick();
  }
  new ResizeObserver(resize).observe(host);

  /* the loop */
  let raf = 0, t0 = performance.now();
  function frame(now) {
    raf = 0; if (!live) return;
    let still = true;
    for (const id in target) {
      const t = target[id], c = cur[id] || (cur[id] = t.slice());
      for (let k = 0; k < 3; k++) { const d = t[k] - c[k]; if (Math.abs(d) > 0.01) { c[k] += o.reduce ? d : d * 0.16; still = false; } else c[k] = t[k]; }
    }
    if (!o.reduce && !interacted) { view.tt += 0.0009; still = false; } // the idle drift, until the first touch
    for (const [a, b] of [['r', 'tr'], ['theta', 'tt'], ['phi', 'tp'], ['ly', 'tly']]) { const d = view[b] - view[a]; if (Math.abs(d) > 0.0005) { view[a] += o.reduce ? d : d * 0.16; still = false; } else view[a] = view[b]; }
    camera(); place();
    // a route's pulse: one light travelling the route's hops, start to end
    if (route && route.nodes && route.nodes.length > 1 && !o.reduce) {
      const hops = route.nodes.length - 1, u = ((now - t0) / 1400) % hops, i = Math.floor(u);
      A.fromArray(at(route.nodes[i])); B.fromArray(at(route.nodes[i + 1])); pulse.position.copy(A.lerp(B, u - i)); pulse.visible = true; still = false;
    } else pulse.visible = false;
    gl.render(scene, cam); paintLabels();
    if (!still || moving) kick();
  }
  function kick() { if (!raf && live) raf = requestAnimationFrame(frame); }
  function touch() { interacted = true; userMoved = true; }

  /* picking */
  const ray = new THREE.Raycaster(); ray.params.Line = { threshold: 0.4 };
  const ndc = new THREE.Vector2();
  function pick(ev) {
    const r = canvas.getBoundingClientRect(); ndc.set((ev.clientX - r.left) / r.width * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(ndc, cam);
    const hit = ray.intersectObjects(meshes, false)[0];
    if (hit) return { node: byKey.get(hit.object.userData.kind + ':' + hit.instanceId) };
    const bh = beads && ray.intersectObject(beads, false)[0];
    if (bh) return { edge: beadEdge[bh.instanceId] };
    const lh = ray.intersectObjects(['route', 'hot', 'gov', 'sub', 'thin'].map((k) => lines[k]), false)[0];
    if (lh) return { edge: (lh.object.userData.list || [])[Math.floor(lh.index / 2)] };
    return {};
  }

  /* controls: drag to turn, wheel or pinch to zoom, click to select */
  const ptrs = new Map(); let downAt = null, pinch = 0;
  canvas.addEventListener('pointerdown', (e) => { canvas.setPointerCapture(e.pointerId); ptrs.set(e.pointerId, [e.clientX, e.clientY]); downAt = [e.clientX, e.clientY]; interacted = true; });
  canvas.addEventListener('pointermove', (e) => {
    if (ptrs.has(e.pointerId)) {
      const p = ptrs.get(e.pointerId), dx = e.clientX - p[0], dy = e.clientY - p[1]; ptrs.set(e.pointerId, [e.clientX, e.clientY]);
      if (ptrs.size === 2) { const [a, b] = [...ptrs.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]); if (pinch) view.tr = Math.max(12, Math.min(400, view.tr * pinch / d)); pinch = d; }
      else { view.tt -= dx * 0.006; view.tp = Math.max(0.2, Math.min(Math.PI - 0.2, view.tp - dy * 0.006)); }
      touch(); kick(); return;
    }
    const h = pick(e), n = h.node || null;
    if ((n && n.id) !== (hover && hover.id)) { hover = n; canvas.style.cursor = n ? 'pointer' : 'grab'; kick(); }
    const r = canvas.getBoundingClientRect(); o.onHoverEdge(n ? null : h.edge || null, e.clientX - r.left, e.clientY - r.top);
  });
  const up = (e) => {
    ptrs.delete(e.pointerId); if (ptrs.size < 2) pinch = 0;
    if (downAt && Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) < 5) { const h = pick(e); if (h.node) o.onPick(h.node.id); }
    downAt = null;
  };
  canvas.addEventListener('pointerup', up); canvas.addEventListener('pointercancel', (e) => { ptrs.delete(e.pointerId); pinch = 0; downAt = null; });
  canvas.addEventListener('pointerleave', () => { if (hover) { hover = null; kick(); } o.onHoverEdge(null); });
  canvas.addEventListener('wheel', (e) => { e.preventDefault(); touch(); view.tr = Math.max(12, Math.min(400, view.tr * (1 + Math.sign(e.deltaY) * 0.1))); kick(); }, { passive: false });
  canvas.addEventListener('keydown', (e) => {
    const k = e.key;
    if (k === 'ArrowLeft') view.tt -= 0.15; else if (k === 'ArrowRight') view.tt += 0.15;
    else if (k === 'ArrowUp') view.tp = Math.max(0.2, view.tp - 0.12); else if (k === 'ArrowDown') view.tp = Math.min(Math.PI - 0.2, view.tp + 0.12);
    else if (k === '+' || k === '=') view.tr = Math.max(12, view.tr * 0.85); else if (k === '-') view.tr = Math.min(400, view.tr * 1.18);
    else if (k === ']' || k === '[') { const order = nodes.slice().sort((a, b) => (b.shown_edges || 0) - (a.shown_edges || 0)); const i = order.findIndex((n) => n.id === sel); const nx = order[(i + (k === ']' ? 1 : order.length - 1)) % order.length]; if (nx) o.onPick(nx.id); }
    else return;
    touch(); e.preventDefault(); kick();
  });

  return {
    set(ns, es, pos, meta) {
      nodes = ns; edges = es; if (meta) { center = meta.center; totals = meta.totals || {}; } for (const id in pos) target[id] = pos[id];
      canvas.setAttribute('aria-label', 'Graph of ' + ns.length + ' nodes and ' + es.length + ' connections, on rings by relation. The list view has the same as tables. Arrow keys turn the view; [ and ] step through the nodes.');
      build(); kick();
    },
    positions(pos, done, rg) {
      target = Object.assign({}, pos); moving = !done;
      if (rg) { ringInfo = rg; drawRings(); grid.visible = !!rg.place; }
      if (!userMoved) fit();
      kick();
    },
    select(id) { sel = id; kick(); },
    route(r) { route = r; t0 = performance.now(); kick(); },
    busy(id, on) { on ? busyIds.add(id) : busyIds.delete(id); kick(); },
    refit() { userMoved = false; fit(); kick(); },
    pause() { live = false; if (raf) cancelAnimationFrame(raf); raf = 0; },
    resume() { live = true; kick(); }
  };
}
