/* The knowledge graph in three.js (G-2), loaded on /graph/ only, where WebGL works. Calm by default: seen from
   nearly straight above, the centre in the middle and each family of relations as one hub in its own sector,
   labelled with its name and count; open a family (click its hub or its label) and its members fan out across the
   sector. Each kind is a shape and each family its own line (solid roles, dotted holdings, dashed subsidiaries), so
   nothing depends on colour. Lines are thin, faint arcs that bend through their family's hub, never across the
   centre, and brighten for the selection, the pointer and a route. The selection accent (--accent-hi) is only the
   selection's halo and a route; the marker stays the highlight (Trace). Labels have a budget: the centre, the
   families, the open family's first eight, and whatever is selected or under the pointer; a label that would sit on
   another is not drawn. Frames are drawn only while something moves, never while the tab is hidden or the list view
   is open; reduced motion has no tween or pulse. Keyboard on the canvas: arrows turn, + and - zoom, [ and ] step
   the selection, Esc folds the open family. */
import * as THREE from '/vendor/three/0.187.0/three.module.js';
import { FAMILY, RINGS } from '/graph/model.js';

const GEOM = {
  cube: () => new THREE.BoxGeometry(1.5, 1.5, 1.5),
  sphere: () => new THREE.SphereGeometry(0.9, 20, 14),
  octahedron: () => new THREE.OctahedronGeometry(1.15),
  coin: () => new THREE.CylinderGeometry(1, 1, 0.3, 28),
  pin: () => new THREE.ConeGeometry(0.8, 1.8, 16).rotateX(Math.PI),
  ring: () => new THREE.TorusGeometry(0.8, 0.24, 10, 30),
  hexagon: () => new THREE.CylinderGeometry(0.95, 0.95, 0.7, 6),
  tri: () => new THREE.ConeGeometry(1.05, 1.6, 3)
};
const SEG = 10; // segments per arc

export function mount(host, o) {
  const css = getComputedStyle(document.documentElement), tok = (n) => new THREE.Color(css.getPropertyValue(n).trim() || '#888');
  const canvas = document.createElement('canvas');
  canvas.className = 'gx-gl'; canvas.tabIndex = 0; canvas.setAttribute('role', 'img');
  host.prepend(canvas);
  const gl = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'low-power' });
  gl.setPixelRatio(Math.min(2, devicePixelRatio || 1));
  const BG = tok('--bg-2'), scene = new THREE.Scene(); scene.background = BG;
  scene.add(new THREE.HemisphereLight(0xffffff, 0x3a4652, 1.7));
  const sun = new THREE.DirectionalLight(0xffffff, 1.1); sun.position.set(30, 60, 40); scene.add(sun);
  const cam = new THREE.PerspectiveCamera(40, 1, 0.5, 2000);
  // nearly top-down (17 degrees off vertical); orbit stays available
  const view = { r: 70, theta: 0, phi: 0.3, tr: 70, tt: 0, tp: 0.3, ox: 0, oy: 0 };
  const world = new THREE.Group(); scene.add(world);
  const C = { mist: tok('--mist'), soft: tok('--soft'), slate: tok('--slate'), line: tok('--line'), ink: tok('--ink'), marker: tok('--accent-hi') };
  const lm = (c, op) => new THREE.LineBasicMaterial({ color: c, transparent: true, opacity: op });
  const dm = (c, op, d, g) => new THREE.LineDashedMaterial({ color: c, transparent: true, opacity: op, dashSize: d, gapSize: g });
  const mats = { hub: lm(C.line, 0.9), gov: lm(C.soft, 0.25), hold: dm(C.mist, 0.35, 0.1, 0.32), sub: dm(C.slate, 0.35, 0.3, 0.4), unc: dm(C.soft, 0.3, 0.15, 0.5), thin: lm(C.mist, 0.25), hot: lm(C.ink, 0.9), route: lm(C.marker, 1) };
  const halo = new THREE.Mesh(new THREE.RingGeometry(1, 1.1, 48), new THREE.MeshBasicMaterial({ color: C.marker, transparent: true, opacity: 0.75, side: THREE.DoubleSide, depthTest: false }));
  halo.renderOrder = 5; halo.visible = false; world.add(halo);
  const pulse = new THREE.Mesh(new THREE.SphereGeometry(0.45, 16, 12), new THREE.MeshBasicMaterial({ color: C.marker })); pulse.visible = false; world.add(pulse);

  let nodes = [], edges = [], aggs = [], cur = {}, target = {}, sectors = {}, meshes = [], hubs = [], lines = {};
  let sel = null, route = null, hover = null, busyIds = new Set(), live = true, moving = true, userMoved = false, center = null, totals = {}, open = null, rg = {}, top = new Set();
  const byKey = new Map();
  const scale = (n) => n.id === center ? 1.7 : 0.75 + 0.1 * Math.min(4, Math.sqrt(n.shown_edges || 0)); // a narrow range
  const hubR = (a) => Math.min(3.2, 0.9 + 0.28 * Math.sqrt(a.count)); // by the square root of its count
  const hubK = (a) => (open && a.fam !== open ? 0.8 : 1); // the others shrink a little while a family is open
  const fam = (e) => FAMILY[e.kind] || 'rel';
  // where a family's name goes: just outside its hub, or on the open family's header
  const famAt = (a) => { const p = target[a.id] || [0, 0, 0], r = Math.hypot(p[0], p[2]) || 1, k = a.fam === open ? 1 : (r + hubR(a) * hubK(a) + 1.2) / r; return [p[0] * k, 0, p[2] * k]; };
  const onRoute = (e) => !!(route && route.edges && route.edges.includes(e.id));

  function build() {
    for (const m of meshes.concat(hubs)) { world.remove(m); m.traverse((x) => { if (x.geometry) x.geometry.dispose(); if (x.material) x.material.dispose(); }); }
    meshes = []; hubs = []; byKey.clear();
    const kinds = {}; for (const n of nodes) (kinds[n.kind] = kinds[n.kind] || []).push(n);
    for (const [k, list] of Object.entries(kinds)) {
      const d = o.kinds[k] || o.kinds.org;
      const m = new THREE.InstancedMesh(GEOM[d.shape](), new THREE.MeshLambertMaterial({ color: 0xffffff }), list.length);
      m.userData = { kind: k, list, tint: tok(d.tint) };
      list.forEach((n, i) => { byKey.set(k + ':' + i, n); m.setColorAt(i, m.userData.tint); });
      world.add(m); meshes.push(m);
    }
    // a family's hub: a flat ring sized by its count, filled faintly so it can be picked, with up to 12 tiny marks of
    // its first members inside (their kinds' shapes and colours) so a folded family shows what is in it. Open, it is
    // only a small outline: the sector's header, its members on the arcs beyond it
    for (const a of aggs) {
      const isOpen = a.fam === open, r = isOpen ? 1.1 : hubR(a), tint = tok((o.kinds[a.kind] || o.kinds.org).tint);
      const g = new THREE.Mesh(new THREE.CircleGeometry(r, 40).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: tint, transparent: true, opacity: isOpen ? 0 : 0.14, depthWrite: false }));
      g.add(new THREE.Mesh(new THREE.RingGeometry(r * (isOpen ? 0.82 : 0.92), r, 40).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: isOpen ? C.ink : tint, side: THREE.DoubleSide })));
      if (!isOpen) {
        const by = {}, m = (a.marks || []).length; (a.marks || []).forEach((k, i) => (by[k] = by[k] || []).push(i));
        for (const [k, idx] of Object.entries(by)) {
          const d = o.kinds[k] || o.kinds.org, im = new THREE.InstancedMesh(GEOM[d.shape](), new THREE.MeshLambertMaterial({ color: tok(d.tint) }), idx.length), s = r * 0.12;
          idx.forEach((i, j) => { const q = r * 0.62 * Math.sqrt((i + 0.5) / m), t = i * 2.39996; M.compose(V.set(Math.cos(t) * q, 0.3, Math.sin(t) * q), Q, SC.set(s, s, s)); im.setMatrixAt(j, M); });
          g.add(im);
        }
      }
      g.scale.setScalar(hubK(a)); g.userData = { agg: a }; world.add(g); hubs.push(g);
    }
    for (const l of Object.values(lines)) { world.remove(l); l.geometry.dispose(); }
    lines = {};
    for (const k of Object.keys(mats)) { lines[k] = new THREE.LineSegments(new THREE.BufferGeometry(), mats[k]); world.add(lines[k]); }
  }
  const at = (id) => cur[id] || target[id] || [0, 0, 0];
  const M = new THREE.Matrix4(), Q = new THREE.Quaternion(), V = new THREE.Vector3(), SC = new THREE.Vector3(), A = new THREE.Vector3(), B = new THREE.Vector3(), K = new THREE.Vector3();
  // an arc's bend: a tie to the centre bends through its family's hub; any other bends away from the centre
  function ctrl(a, b) {
    const other = a === center ? b : b === center ? a : null, f = other && (rg[other] || {}).ring;
    if (f && (sectors[f] || {}).bend) return K.fromArray(sectors[f].bend);
    if (f && target['fam:' + f]) return K.fromArray(at('fam:' + f));
    A.fromArray(at(a)); B.fromArray(at(b)); K.addVectors(A, B).multiplyScalar(0.5);
    const len = A.distanceTo(B), m = Math.hypot(K.x, K.z) || 1;
    return K.set(K.x + K.x / m * len * 0.25, K.y, K.z + K.z / m * len * 0.25);
  }
  const bez = (a, b, c, t, out) => out.set((1 - t) ** 2 * a.x + 2 * (1 - t) * t * c.x + t * t * b.x, (1 - t) ** 2 * a.y + 2 * (1 - t) * t * c.y + t * t * b.y, (1 - t) ** 2 * a.z + 2 * (1 - t) * t * c.z + t * t * b.z);
  function arcs(list, idOf) {
    const out = new Float32Array(list.length * SEG * 6), P = new THREE.Vector3(), R = new THREE.Vector3(), a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3();
    list.forEach((e, i) => {
      const [s, t] = idOf(e); a.fromArray(at(s)); b.fromArray(at(t)); c.copy(ctrl(s, t));
      for (let j = 0; j < SEG; j++) { bez(a, b, c, j / SEG, P); bez(a, b, c, (j + 1) / SEG, R); out.set([P.x, P.y, P.z, R.x, R.y, R.z], (i * SEG + j) * 6); }
    });
    return out;
  }
  function place() {
    const dimming = !!route, keep = new Set(route ? route.nodes : []), col = new THREE.Color();
    for (const m of meshes) {
      m.userData.list.forEach((n, i) => {
        const p = at(n.id), s = scale(n); M.compose(V.set(p[0], p[1], p[2]), Q, SC.set(s, s, s)); m.setMatrixAt(i, M);
        m.setColorAt(i, dimming && !keep.has(n.id) ? col.copy(m.userData.tint).lerp(BG, 0.8) : m.userData.tint);
      });
      m.instanceMatrix.needsUpdate = true; if (m.instanceColor) m.instanceColor.needsUpdate = true; m.computeBoundingSphere();
    }
    for (const h of hubs) { const p = at(h.userData.agg.id); h.position.set(p[0], p[1] - 0.6, p[2]); }
    // lines: the faint spokes to the hubs, each family's own style, the selection's and the pointer's in ink, a route in the accent
    const lists = { hub: [], gov: [], hold: [], sub: [], unc: [], thin: [], hot: [], route: [] }, hv = hover && hover.id;
    for (const a of aggs) if (a.fam !== open) lists.hub.push({ id: 'hub:' + a.fam, source: center, target: a.id, hub: true }); // the open one's header sits on its arc, without a spoke
    for (const e of edges) {
      if (onRoute(e)) lists.route.push(e);
      else if (e.unconfirmed) lists.unc.push(e); // a role its latest filing does not confirm: never solid
      else if (!dimming && [sel, hv].some((x) => x && x !== center && (e.source === x || e.target === x))) lists.hot.push(e);
      else (lists[fam(e)] || lists.thin).push(e);
    }
    for (const k of Object.keys(lists)) {
      const list = lists[k], g = lines[k].geometry;
      g.setAttribute('position', new THREE.BufferAttribute(k === 'hub' ? new Float32Array(list.flatMap((e) => [...at(e.source), ...at(e.target)])) : arcs(list, (e) => [e.source, e.target]), 3)); g.computeBoundingSphere();
      if (k === 'hold' || k === 'sub' || k === 'unc') lines[k].computeLineDistances();
      lines[k].userData.list = list;
    }
    for (const k of ['gov', 'hold', 'sub', 'unc', 'thin']) mats[k].opacity = dimming ? 0.08 : k === 'hold' || k === 'sub' || k === 'unc' ? 0.35 : 0.25;
    const sn = nodes.find((n) => n.id === sel);
    halo.visible = !!sn;
    if (sn) { const p = at(sn.id), s = scale(sn) * 1.35; halo.position.set(p[0], p[1], p[2]); halo.scale.set(s, s, s); halo.quaternion.copy(cam.quaternion); }
  }

  /* labels: placed in priority order (the centre, the families, the selection, the pointer, a route, the open
     family's first eight), each at the first free spot around its point; one that has none is not drawn, unless it
     must be, and then it steps down until it is clear. Widths are measured, so nothing is drawn on top of another. */
  const labels = new Map(), famLabels = new Map(), widths = new Map();
  if (document.fonts) document.fonts.ready.then(() => { widths.clear(); kick(); }); // measured again in the real face
  const short = (t, full) => full || t.length <= 26 ? t : t.slice(0, 24).trimEnd() + '…';
  const measure = (span) => { const k = span.className + '|' + span.textContent; if (!widths.has(k)) { const was = span.hidden; span.hidden = false; const x = [span.offsetWidth, span.offsetHeight]; span.hidden = was; if (!x[0]) return [span.textContent.length * 8, 24]; widths.set(k, x); } return widths.get(k); }; // width and height; a hidden span has none, so it is shown for the measure, and a guess is never kept
  function paintLabels() {
    const w = canvas.clientWidth, h = canvas.clientHeight, placed = [], cr = canvas.getBoundingClientRect();
    const free = (b) => b[0] >= 0 && b[2] <= w && b[1] >= 0 && b[3] <= h && !placed.some((p) => b[0] < p[2] + 2 && b[2] + 2 > p[0] && b[1] < p[3] + 1 && b[3] + 1 > p[1]);
    for (const ov of host.querySelectorAll('.gx-keyfloat, .gx-zoom')) { const k = ov.getBoundingClientRect(); if (k.width) placed.push([k.left - cr.left - 4, k.top - cr.top - 4, k.right - cr.left + 4, k.bottom - cr.top + 4]); } // no name under the key or the zoom buttons
    const proj = (p) => { V.set(p[0], p[1], p[2]).project(cam); return V.z < 1 ? [(V.x + 1) / 2 * w, (1 - V.y) / 2 * h] : null; };
    // dir: 'left', 'right', or a unit vector on the screen, for a name set radially (beyond its point, along the ray)
    // g: the gap from the point, past the shape drawn there
    const put = (span, x0, y0, [tw, H], must, dir, g = 8) => {
      const ray = Array.isArray(dir), left = ray ? dir[0] < 0 : dir === 'left', tries = [];
      if (ray) { const ax = x0 + dir[0] * (g + 1), ay = y0 + dir[1] * (g + 1); tries.push(Math.abs(dir[1]) > 0.85 ? [ax - tw / 2, dir[1] > 0 ? ay : ay - H] : [left ? ax - tw : ax, ay - H / 2]); }
      tries.push(...(left ? [[x0 - tw - g, y0 - H / 2], [x0 + g, y0 - H / 2]] : [[x0 + g, y0 - H / 2], [x0 - tw - g, y0 - H / 2]]), [x0 - tw / 2, y0 + g], [x0 - tw / 2, y0 - H - g]);
      let b = null;
      for (const [x, y] of tries) { const c = [Math.max(2, Math.min(w - tw - 2, x)), Math.max(2, Math.min(h - H - 2, y))]; const bb = [c[0], c[1], c[0] + tw, c[1] + H]; if (free(bb)) { b = bb; break; } }
      // one that must be shown takes the nearest free spot: each try stepped up and down, nearest first
      for (let k = 1; k < 24 && !b && must; k++) for (const [x, y] of tries) { for (const s of [1, -1]) { const xx = Math.max(2, Math.min(w - tw - 2, x)), yy = Math.max(2, Math.min(h - H - 2, y + s * k * (H + 2))), bb = [xx, yy, xx + tw, yy + H]; if (free(bb)) { b = bb; break; } } if (b) break; }
      span.hidden = !b; if (!b) return false;
      placed.push(b); span.style.transform = 'translate(' + Math.round(b[0]) + 'px,' + Math.round(b[1]) + 'px)'; return true;
    };
    // the hubs and the centre are in the way too: a name is never set on a ring
    const px = (p, r) => { const c = proj(p), e = proj([p[0] + r, p[1], p[2]]); return c && e ? Math.hypot(e[0] - c[0], e[1] - c[1]) : 6; };
    const disc = (p, r) => { const c = proj(p), q = px(p, r); if (c) placed.push([c[0] - q, c[1] - q, c[0] + q, c[1] + q]); };
    for (const a of aggs) disc(at(a.id), (a.fam === open ? 1.1 : hubR(a)) * hubK(a));
    // a selected node's halo reaches 1.5 of its scale (scale 1.35 × the ring's outer 1.1): a name clears the halo too
    const reach = (n) => scale(n) * (n.id === sel ? 1.5 : 0.95);
    for (const n of nodes) if (n.id !== center) disc(at(n.id), reach(n)); // and the members: a name sits on no node
    const cn = center && nodes.find((n) => n.id === center); if (cn) disc(at(center), Math.max(1.6, reach(cn)));
    const want = new Map(), cpt = proj([0, 0, 0]) || [w / 2, h / 2];
    const out = (pt, k) => { const dx = pt[0] - cpt[0], dy = pt[1] - cpt[1], m = Math.hypot(dx, dy) || 1; return [k * dx / m, k * dy / m]; };
    const node = (id, must) => {
      if (!id || want.has(id)) return; const n = nodes.find((x) => x.id === id); if (!n) return;
      const pt = proj(at(id)); if (!pt) return;
      let span = labels.get(id); if (!span) { span = document.createElement('span'); span.setAttribute('aria-hidden', 'true'); span.dataset.for = id; labels.set(id, span); o.labels.append(span); } // a name is for the eye; the panel and the list say it to a screen reader
      const full = id === sel || (hover && hover.id === id) || busyIds.has(id), text = short(n.label, full) + (busyIds.has(id) ? ' · loading…' : '');
      span.className = 'gx-label' + (id === sel ? ' is-sel' : '') + (id === center ? ' is-centre' : ''); if (span.textContent !== text) span.textContent = text; span.style.opacity = route && !route.nodes.includes(id) ? 0.4 : 1;
      // the open family's names on the outer side of its arcs, along the ray from the centre
      if (put(span, pt[0], pt[1], measure(span), must, id !== center && (rg[id] || {}).ring === open ? out(pt, 1) : pt[0] < w / 2 ? 'left' : 'right', px(at(id), reach(n)) + 4)) want.set(id, span);
    };
    // the families: a button each ("Holders · 53") just outside its hub; the open one's on its header, at the head of
    // its arc, saying how many are drawn
    for (const a of aggs) {
      let span = famLabels.get(a.fam);
      if (!span) { span = document.createElement('span'); span.className = 'gx-fam'; famLabels.set(a.fam, span); o.labels.append(span); }
      const t = totals[a.fam], isOpen = a.fam === open, text = RINGS[a.fam].name + ' · ' + (isOpen && t && t.shown < t.total ? t.shown + ' of ' + t.total : a.count);
      if (span.dataset.text !== text + isOpen) {
        span.dataset.text = text + isOpen;
        const b = document.createElement('button'); b.type = 'button'; b.className = 'gx-fam-btn'; b.dataset.fam = a.fam; b.textContent = text; b.setAttribute('aria-expanded', String(isOpen));
        b.setAttribute('aria-label', (isOpen ? 'Fold ' : 'Open ') + RINGS[a.fam].name + ', ' + a.count); b.addEventListener('click', () => o.onFamily(a.fam));
        span.replaceChildren(b);
        if (isOpen && t && t.shown < t.total) { const s = document.createElement('button'); s.type = 'button'; s.className = 'gx-ring-all'; s.textContent = 'show all'; s.addEventListener('click', () => o.onShowAll(a.fam)); span.append(' · ', s); }
      }
      const pt = proj(famAt(a)); if (!pt) { span.hidden = true; continue; }
      put(span, pt[0], pt[1], measure(span), true, out(pt, 1), isOpen ? px(at(a.id), 1.1) + 4 : 8);
    }
    for (const [f, span] of famLabels) if (!aggs.some((a) => a.fam === f)) { span.remove(); famLabels.delete(f); }
    node(center, true); // after the families, whose names are tied to their rings; the centre's is short and moves
    node(sel, true); node(hover && hover.id, true);
    for (const id of route ? route.nodes : []) node(id, true);
    for (const id of busyIds) node(id, true);
    for (const id of top) node(id, false);
    for (const [id, span] of labels) if (!want.has(id)) { span.remove(); labels.delete(id); }
  }

  /* the camera: fitted so the graph and its labels fill the canvas, unless the reader has moved it */
  function fit() {
    // what is drawn and the families' names, with room beyond the open family's arcs for its names, to 80%
    const pts = Object.entries(target).map(([id, p]) => { const r = Math.hypot(p[0], p[2]) || 1, k = (rg[id] || {}).ring === open && id !== center ? (r + 5) / r : 1; return [p[0] * k, p[1], p[2] * k]; }).concat(aggs.map(famAt));
    // the centre and the hubs are drawn with a size: their edges (the centre's selection ring too), not only their
    // middles, fit, or with few neighbours the centre spills off the canvas (PM, 14 Dec: Ball's and Abbott's classes)
    const ext = (p, r) => [[p[0] + r, p[1], p[2]], [p[0] - r, p[1], p[2]], [p[0], p[1] + r, p[2]], [p[0], p[1] - r, p[2]], [p[0], p[1], p[2] + r], [p[0], p[1], p[2] - r]];
    const cn = nodes.find((n) => n.id === center); if (cn && target[center]) pts.push(...ext(target[center], scale(cn) * 1.4));
    for (const a of aggs) if (target[a.id]) pts.push(...ext(target[a.id], (a.fam === open ? 1.1 : hubR(a)) * hubK(a) * 1.2));
    if (pts.length < 2) return;
    // names keep their pixel width: the graph gets what the widest name each side leaves of 80% across (40% at least)
    const W = canvas.clientWidth || 800, H = canvas.clientHeight || 500, lab = [0, 0], hl = 50 / H, save = view.r;
    for (const a of aggs) { const p = famAt(a); if (a.fam === open || Math.abs(p[2]) > 0.85 * Math.hypot(p[0], p[2])) continue; const f = famLabels.get(a.fam); lab[p[0] < 0 ? 0 : 1] = Math.max(lab[p[0] < 0 ? 0 : 1], ((f ? measure(f)[0] : (RINGS[a.fam].name.length + 5) * 7.5) + 12) * 2 / W); }
    // fitted into R (canvas pixels): camera distance, shift, and the box taken, names included (NDC)
    const run = (R) => {
      const hw = (R[2] - R[0]) / W, hh = (R[3] - R[1]) / H, rx = (R[0] + R[2]) / W - 1, ry = 1 - (R[1] + R[3]) / H;
      const tx = Math.max(0.4 * hw, 0.8 * hw - (lab[0] + lab[1]) / 2), ty = 0.8 * hh; let d = 60, cx = 0, cy = 0, e = 1, X = [0, 0, 0, 0];
      view.ox = view.oy = 0; cam.clearViewOffset(); // measured unshifted: camera() would re-apply the last fit's shift
      for (let k = 0; k < 3; k++) {
        view.r = d; camera(); cam.updateMatrixWorld(); X = [1, 1, -1, -1];
        for (const t of pts) { V.set(t[0], t[1], t[2]).project(cam); X = [Math.min(X[0], V.x), Math.min(X[1], V.y), Math.max(X[2], V.x), Math.max(X[3], V.y)]; }
        e = Math.max(0.06, (X[2] - X[0]) / 2 / tx, (X[3] - X[1]) / 2 / ty); cx = (X[0] + X[2]) / 2 / e; cy = (X[1] + X[3]) / 2 / e;
        d = Math.min(400, Math.max(14, d * e));
      }
      const ox = rx - cx, oy = ry - cy; return { d, ox, oy, b: [X[0] / e + ox - lab[0], X[1] / e + oy - hl, X[2] / e + ox + lab[1], X[3] / e + oy + hl] };
    };
    // the whole canvas; if that reaches under the open key, slid right or up (a little smaller if need be), else the
    // clear part beside the key
    let f = run([0, 0, W, H]); const kq = host.querySelector('.gx-keyfloat[open]');
    if (kq) {
      const c = canvas.getBoundingClientRect(), q = kq.getBoundingClientRect(), k = [(q.left - c.left) / W * 2 - 1, 1 - (q.bottom - c.top) / H * 2, (q.right - c.left) / W * 2 - 1, 1 - (q.top - c.top) / H * 2];
      const g = [f.b[0] + lab[0], f.b[1] + hl, f.b[2] - lab[1], f.b[3] - hl], ov = (b) => b[0] < k[2] && b[2] > k[0] && b[1] < k[3] && b[3] > k[1];
      let z = 1;
      for (; z > 0.55; z -= 0.08) { // a little smaller each time, until a slide clears the key
        const b = [g[0] * z - lab[0], g[1] * z - hl, g[2] * z + lab[1], g[3] * z + hl]; let dx = 0, dy = 0;
        if (ov(b)) { const sx = k[2] + 0.03 - b[0], sy = k[3] + 0.03 - b[1], okx = b[2] + sx <= 0.98, oky = b[3] + sy <= 0.98; if (okx && (!oky || sx <= sy)) dx = sx; else if (oky) dy = sy; else continue; }
        f.d /= z; f.ox = f.ox * z + dx; f.oy = f.oy * z + dy; break;
      }
      if (z <= 0.55) f = run(clear(W, H, c, q));
    }
    view.ox = f.ox; view.oy = f.oy; view.r = save; view.tr = f.d;
  }
  // the larger (by its smaller side) of the parts right of the key and above it, in canvas pixels
  function clear(W, H, c, q) {
    const right = [q.right - c.left + 8, 0, W, H], above = [0, 0, W, q.top - c.top - 8];
    const m = (r) => Math.min(r[2] - r[0], r[3] - r[1]); return m(right) >= m(above) ? right : above;
  }
  // for the checks: every node's and hub's box on the screen, as drawn
  canvas.gxBoxes = () => { const c = canvas.getBoundingClientRect(), w = canvas.clientWidth, h = canvas.clientHeight, b = (p, r) => { V.set(p[0], p[1], p[2]).project(cam); const x = (V.x + 1) / 2 * w + c.left, y = (1 - V.y) / 2 * h + c.top; V.set(p[0] + r, p[1], p[2]).project(cam); const q = Math.abs((V.x + 1) / 2 * w + c.left - x); return { left: x - q, right: x + q, top: y - q, bottom: y + q }; }; return nodes.map((n) => Object.assign(b(at(n.id), scale(n) * 0.95), { id: n.id })).concat(aggs.map((a) => b(at(a.id), (a.fam === open ? 1.1 : hubR(a)) * hubK(a)))); };
  function camera() {
    cam.position.set(view.r * Math.sin(view.phi) * Math.sin(view.theta), view.r * Math.cos(view.phi), view.r * Math.sin(view.phi) * Math.cos(view.theta));
    cam.lookAt(0, 0, 0);
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (w && h && (view.ox || view.oy)) cam.setViewOffset(w, h, -view.ox * w / 2, view.oy * h / 2, w, h); else cam.clearViewOffset();
  }
  function resize() {
    const w = host.clientWidth, h = host.clientHeight; if (!w || !h) return;
    gl.setSize(w, h, false); canvas.style.width = w + 'px'; canvas.style.height = h + 'px'; cam.aspect = w / h; cam.updateProjectionMatrix();
    if (!userMoved) fit(); kick();
  }
  new ResizeObserver(resize).observe(host);
  host.addEventListener('toggle', (e) => { if (e.target.id === 'gx-key' && !userMoved) { fit(); kick(); } }, true); // the key opened or closed: refit round it

  /* the loop: frames only while something moves */
  let raf = 0, t0 = performance.now();
  function frame(now) {
    raf = 0; if (!live) return;
    let still = true;
    for (const id in target) {
      const t = target[id], c = cur[id] || (cur[id] = t.slice());
      for (let k = 0; k < 3; k++) { const d = t[k] - c[k]; if (Math.abs(d) > 0.01) { c[k] += o.reduce ? d : d * 0.18; still = false; } else c[k] = t[k]; }
    }
    for (const [a, b] of [['r', 'tr'], ['theta', 'tt'], ['phi', 'tp']]) { const d = view[b] - view[a]; if (Math.abs(d) > 0.0005) { view[a] += o.reduce ? d : d * 0.18; still = false; } else view[a] = view[b]; }
    camera(); place();
    // a route's pulse: one light travelling the route's arcs, start to end
    if (route && route.nodes && route.nodes.length > 1 && !o.reduce) {
      const hops = route.nodes.length - 1, u = ((now - t0) / 1400) % hops, i = Math.floor(u), s = route.nodes[i], t = route.nodes[i + 1];
      const c = ctrl(s, t).clone(); A.fromArray(at(s)); B.fromArray(at(t)); bez(A, B, c, u - i, pulse.position); pulse.visible = true; still = false;
    } else pulse.visible = false;
    gl.render(scene, cam); paintLabels();
    if (!still || moving) kick();
  }
  function kick() { if (!raf && live) raf = requestAnimationFrame(frame); }
  function touch() { userMoved = true; }

  /* picking: a node, a family's hub, or a connection */
  const ray = new THREE.Raycaster(); ray.params.Line = { threshold: 0.35 };
  const ndc = new THREE.Vector2();
  function pick(ev) {
    const r = canvas.getBoundingClientRect(); ndc.set((ev.clientX - r.left) / r.width * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(ndc, cam);
    const hit = ray.intersectObjects(meshes, false)[0];
    if (hit) return { node: byKey.get(hit.object.userData.kind + ':' + hit.instanceId) };
    const hh = ray.intersectObjects(hubs, false)[0];
    if (hh) return { family: hh.object.userData.agg.fam };
    const lh = ray.intersectObjects(['route', 'hot', 'gov', 'hold', 'sub', 'thin'].map((k) => lines[k]), false)[0];
    if (lh) return { edge: (lh.object.userData.list || [])[Math.floor(lh.index / 2 / SEG)] };
    return {};
  }

  /* controls: drag to turn, wheel or pinch to zoom, click to select or to open a family. Pointers are read on the
     host, so a finger that lands on a family's name (a button over the canvas) still counts toward a drag or a pinch
     (a pinch begun on one was lost: PM, 18 Dec); a mouse on a name stays a plain click. A name's pointer is never
     captured and never picks; once it has moved or joined a pinch, the click it would end in is swallowed. */
  const ptrs = new Map(); let downAt = null, pinch = 0, swallow = false, swallowAt = 0, nameDown = null;
  const onName = (e) => e.target !== canvas && e.pointerType !== 'mouse' && e.target.closest && e.target.closest('.gx-labels button');
  host.addEventListener('pointerdown', (e) => {
    const name = onName(e); if (e.target !== canvas && !name) return;
    if (!ptrs.size) { swallow = false; nameDown = null; } // a new gesture
    if (!name) { try { canvas.setPointerCapture(e.pointerId); } catch (x) { /* a pointer the browser no longer tracks */ } } else nameDown = [e.clientX, e.clientY];
    ptrs.set(e.pointerId, [e.clientX, e.clientY]);
    downAt = name || ptrs.size > 1 ? null : [e.clientX, e.clientY]; // a second finger makes it a pinch, never a tap
    if (ptrs.size > 1 && nameDown) swallow = true;
  });
  host.addEventListener('pointermove', (e) => {
    if (ptrs.has(e.pointerId)) {
      const p = ptrs.get(e.pointerId), dx = e.clientX - p[0], dy = e.clientY - p[1]; ptrs.set(e.pointerId, [e.clientX, e.clientY]);
      if (nameDown && Math.hypot(e.clientX - nameDown[0], e.clientY - nameDown[1]) >= 5) swallow = true;
      if (ptrs.size === 2) { const [a, b] = [...ptrs.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]); if (pinch) view.tr = Math.max(12, Math.min(400, view.tr * pinch / d)); pinch = d; }
      else { view.tt -= dx * 0.006; view.tp = Math.max(0.05, Math.min(1.1, view.tp - dy * 0.006)); }
      touch(); kick(); return;
    }
    if (e.target !== canvas) return;
    const h = pick(e), n = h.node || null;
    if ((n && n.id) !== (hover && hover.id)) { hover = n; kick(); }
    canvas.style.cursor = n || h.family ? 'pointer' : 'grab';
    const r = canvas.getBoundingClientRect(); o.onHoverEdge(n ? null : h.edge || null, e.clientX - r.left, e.clientY - r.top);
  });
  const up = (e) => {
    if (!ptrs.has(e.pointerId)) return;
    ptrs.delete(e.pointerId); if (ptrs.size < 2) pinch = 0; if (!ptrs.size) { nameDown = null; swallowAt = performance.now(); }
    if (downAt && Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) < 5) { const h = pick(e); if (h.node) o.onPick(h.node.id); else if (h.family) o.onFamily(h.family); }
    downAt = null;
  };
  host.addEventListener('pointerup', up); host.addEventListener('pointercancel', (e) => { ptrs.delete(e.pointerId); pinch = 0; downAt = null; if (!ptrs.size) nameDown = null; });
  // only the click that ends that gesture (within half a second); a keyboard Enter or Space on a name is never swallowed
  host.addEventListener('click', (e) => { if (swallow && performance.now() - swallowAt < 500 && e.target.closest && e.target.closest('.gx-labels button')) { e.preventDefault(); e.stopPropagation(); } swallow = false; }, true);
  canvas.addEventListener('pointerleave', () => { if (hover) { hover = null; kick(); } o.onHoverEdge(null); });
  canvas.addEventListener('wheel', (e) => { e.preventDefault(); touch(); view.tr = Math.max(12, Math.min(400, view.tr * (1 + Math.sign(e.deltaY) * 0.1))); kick(); }, { passive: false });
  canvas.addEventListener('keydown', (e) => {
    const k = e.key;
    if (k === 'ArrowLeft') view.tt -= 0.15; else if (k === 'ArrowRight') view.tt += 0.15;
    else if (k === 'ArrowUp') view.tp = Math.max(0.05, view.tp - 0.12); else if (k === 'ArrowDown') view.tp = Math.min(1.1, view.tp + 0.12);
    else if (k === '+' || k === '=') view.tr = Math.max(12, view.tr * 0.85); else if (k === '-') view.tr = Math.min(400, view.tr * 1.18);
    else if (k === ']' || k === '[') { const order = nodes.slice().sort((a, b) => (b.shown_edges || 0) - (a.shown_edges || 0)); const i = order.findIndex((n) => n.id === sel); const nx = order[(i + (k === ']' ? 1 : order.length - 1)) % order.length]; if (nx) o.onPick(nx.id); }
    else return;
    touch(); e.preventDefault(); kick();
  });

  return {
    set(ns, es, pos, meta) {
      nodes = ns; edges = es; for (const id in pos) target[id] = pos[id];
      if (meta) { center = meta.center; totals = meta.totals || {}; aggs = meta.aggs || []; open = meta.open; rg = meta.rg || {}; top = new Set(meta.top || []); }
      const all = (meta && meta.all) || { nodes: ns.length, edges: es.length }, pl = (k, w) => k + ' ' + w + (k === 1 ? '' : 's');
      canvas.setAttribute('aria-label', 'Graph of ' + pl(all.nodes, 'node') + ' and ' + pl(all.edges, 'connection') + ', by family: ' + aggs.map((a) => RINGS[a.fam].name + ' ' + a.count).join(', ') + '. Drawn now: ' + pl(ns.length, 'node') + (open ? ', with ' + RINGS[open].name + ' open' : ' and the families folded') + '. The family buttons open each one; the list view has everything as tables. Arrow keys turn the view; [ and ] step through the nodes.');
      build(); kick();
    },
    positions(pos, done, sc) {
      target = Object.assign({}, pos); moving = !done; if (sc) sectors = sc;
      if (!userMoved) fit();
      kick();
    },
    select(id) { sel = id; kick(); },
    route(r) { route = r; t0 = performance.now(); kick(); },
    busy(id, on) { on ? busyIds.add(id) : busyIds.delete(id); kick(); },
    refit() { userMoved = false; fit(); kick(); },
    zoom(f) { touch(); view.tr = Math.max(12, Math.min(400, view.tr * f)); kick(); }, // f < 1 comes closer
    pause() { live = false; if (raf) cancelAnimationFrame(raf); raf = 0; },
    resume() { live = true; kick(); }
  };
}
