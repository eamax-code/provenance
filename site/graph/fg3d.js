/* The knowledge graph in 3D (G-2, owner 22 Dec): 3d-force-graph 1.79.1 lays it out and runs the camera (orbit, zoom,
   click, hover, drag), three.js 0.178.0 draws it with a bloom glow, and the names float over it (CSS2DRenderer). Loaded
   on /graph/ only, lazily, where WebGL works and motion is welcome; graph.js falls back to the SVG view otherwise, and
   when the context is lost. The same scene as before (model.js): the centre at the origin, one ring per family until
   it is opened, the open family's members. Each kind keeps to its own region of space (forceX/Y/Z), so people, funds,
   subsidiaries and securities never mix. A node's shape, colour, size and glow come from its kind alone: never from its
   connections, holdings or any score. Families' lines keep their styles (solid roles, dotted holdings, dashed
   subsidiaries), so nothing depends on colour. Names have a budget (the centre, the families, the selection, the
   pointer, a route, the open family's first eight) and are never drawn on one another or on a node. The view turns
   slowly on its own only after the layout has settled and nobody has touched it for a while, and never with reduced
   motion; the glow breathes the same way. Keyboard on the canvas: arrows turn, + and - zoom, [ and ] step the
   selection; Esc folds the open family (graph.js). */
import * as THREE from 'three';
import { ForceGraph3D, forceX, forceY, forceZ, UnrealBloomPass, OutputPass, CSS2DRenderer, CSS2DObject } from '/vendor/graph3d/1.79.1/graph3d.min.js';
import { FAMILY, RINGS, SHAPE_D } from '/graph/model.js';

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
// size and glow by kind, and nothing else: no node is bigger or brighter for its connections, holdings or a score
const SIZE = { company: 3.2, person: 2.7, fund: 3, security: 2.6, venue: 2.7, place: 2.6, nonprofit: 2.8, org: 2.6 };
const GLOW = { company: 0.4, person: 0.38, fund: 0.22, security: 0.34, venue: 0.34, place: 0.26, nonprofit: 0.34, org: 0.3 };
// each kind's region (unit directions; the centre sits at the origin, pinned)
const REGION = { person: [-1, 0.55, 0.2], fund: [1, 0.55, -0.2], org: [-0.8, -0.6, -0.4], security: [0.8, -0.6, 0.4], company: [0, 0.95, -0.7], nonprofit: [0, 0.95, 0.8], venue: [0.35, -1, 0.7], place: [-0.35, -1, 0.7] };
const SPAN = 46, HUB = 4.6, HUB_OPEN = 2;
export const sizeNote = 'Shape, colour, size and glow show the kind only, never how connected or how large something is.';

export function mount(host, o) {
  const css = getComputedStyle(document.documentElement), hex = (n) => css.getPropertyValue(n).trim() || '#888888', tok = (n) => new THREE.Color(hex(n));
  const BG = tok('--bg-2'), light = BG.getHSL({}).l > 0.5, phone = () => host.clientWidth < 600;
  const C = { mist: tok('--mist'), soft: tok('--soft'), slate: tok('--slate'), line: tok('--line'), ink: tok('--ink'), marker: tok('--accent-hi') };
  const root = document.createElement('div'); root.className = 'gx-fg'; host.prepend(root);
  const css2d = new CSS2DRenderer({ element: o.labels });
  // three-render-objects calls each extra renderer after the WebGL frame: this one draws the names and runs the
  // per-frame upkeep (selection ring, line styles, camera fit, idle turn, the glow's breath)
  let ready = false; // the first frame is drawn while the graph starts, before the rest of this is set up
  const hook = { domElement: document.createElement('i'), setSize: (w, h) => css2d.setSize(w, h), render: (sc, cam) => ready && frame(sc, cam) };
  // a renderer that cannot start (no context after all) leaves nothing behind: graph.js then draws the SVG view
  let fg; try { fg = new ForceGraph3D(root, { controlType: 'orbit', rendererConfig: { antialias: true, alpha: false, powerPreference: 'high-performance' }, extraRenderers: [hook] }); } catch (e) { root.remove(); throw e; }
  const gl = fg.renderer(), cam = fg.camera(), controls = fg.controls(), canvas = gl.domElement, composer = fg.postProcessingComposer();
  canvas.className = 'gx-gl'; canvas.tabIndex = 0; canvas.setAttribute('role', 'img');
  // a pointer the browser no longer tracks (or a scripted one) must not throw out of the controls
  for (const m of ['setPointerCapture', 'releasePointerCapture']) canvas[m] = function (id) { try { HTMLElement.prototype[m].call(this, id); } catch (e) { /* not an active pointer */ } };
  const pr = () => Math.min(phone() ? 1.5 : 2, devicePixelRatio || 1);
  gl.setPixelRatio(pr()); composer.setPixelRatio(pr());
  // the background as the scene's own colour: cleared in the frame's colour space inside the bloom's buffers (a clear
  // colour set on the renderer reached them in the screen's space, a lighter grey)
  fg.scene().background = BG;
  fg.backgroundColor(hex('--bg-2')).showNavInfo(false).nodeLabel(() => '').linkLabel(() => '').forceEngine('d3').numDimensions(3)
    .cooldownTime(o.reduce ? 0 : 7000).warmupTicks(o.reduce ? 260 : 30).d3AlphaDecay(0.035).d3AlphaMin(0.002).d3VelocityDecay(0.35).linkHoverPrecision(1.2);
  // the glow: a bloom over the frame, then the colour-space output; light themes keep only the shapes' own colour
  const bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), 0.9, 0.2, 0.2); bloom.enabled = !light;
  composer.addPass(bloom); composer.addPass(new OutputPass());
  controls.enableDamping = !o.reduce; controls.dampingFactor = 0.12; controls.autoRotateSpeed = 0.5; controls.minDistance = 8; controls.maxDistance = 900;
  cam.position.set(0, 35, 160); cam.far = 4000; cam.updateProjectionMatrix();

  /* the objects: one geometry and two materials per kind (lit, and dimmed off a route), shared by its nodes */
  const kindOf = (k) => (o.kinds[k] ? k : 'org'), mats = {}, geoms = {};
  const mat = (k) => {
    if (!mats[k]) {
      const t = tok(o.kinds[k].tint), m = (c, e) => new THREE.MeshLambertMaterial({ color: c, emissive: c, emissiveIntensity: e });
      mats[k] = { lit: m(t, GLOW[k]), dim: m(t.clone().lerp(BG, 0.8), 0) };
      geoms[k] = GEOM[o.kinds[k].shape]();
    }
    return mats[k];
  };
  const lm = (c, op) => new THREE.LineBasicMaterial({ color: c, transparent: true, opacity: op });
  const dm = (c, op, d, g) => new THREE.LineDashedMaterial({ color: c, transparent: true, opacity: op, dashSize: d, gapSize: g });
  const LM = { hub: lm(C.line, 0.9), gov: lm(C.soft, 0.32), hold: dm(C.slate, 0.45, 0.5, 1.1), sub: dm(C.slate, 0.45, 1.6, 1.2), unc: dm(C.soft, 0.32, 0.6, 1.8), thin: lm(C.mist, 0.4), hot: lm(C.ink, 0.95), route: lm(C.marker, 1), faint: lm(C.mist, 0.12) };
  // a family's ring and the selection's halo are drawn once into a texture and always face the camera
  const sprite = (draw, s) => { const c = document.createElement('canvas'); c.width = c.height = 128; draw(c.getContext('2d')); const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: t, transparent: true, depthWrite: false })); sp.scale.set(s, s, 1); return sp; };
  const halo = sprite((g) => { g.strokeStyle = hex('--accent-hi'); g.lineWidth = 7; g.beginPath(); g.arc(64, 64, 56, 0, 7); g.stroke(); }, 1); halo.renderOrder = 5; halo.visible = false; halo.raycast = () => {}; fg.scene().add(halo);
  function hubObj(a, isOpen) {
    const tint = hex((o.kinds[a.kind] || o.kinds.org).tint);
    return sprite((g) => {
      g.lineWidth = isOpen ? 6 : 8; g.strokeStyle = isOpen ? hex('--ink') : tint; g.fillStyle = tint; g.globalAlpha = 0.16;
      g.beginPath(); g.arc(64, 64, 58, 0, 7); if (!isOpen) g.fill(); g.globalAlpha = 1; g.stroke();
      if (isOpen) return;
      // up to 12 tiny marks of its first members' kinds, so a folded family shows what is in it
      const m = (a.marks || []).length;
      (a.marks || []).forEach((k, i) => { const d = o.kinds[k] || o.kinds.org, q = 36 * Math.sqrt((i + 0.5) / m), t = i * 2.39996; g.save(); g.translate(64 + Math.cos(t) * q, 64 + Math.sin(t) * q); g.scale(0.55, 0.55); g.fillStyle = g.strokeStyle = hex(d.tint); const p = new Path2D(SHAPE_D[d.shape]); if (d.shape === 'ring') { g.lineWidth = 3.4; g.stroke(p); } else g.fill(p); g.restore(); });
    }, (isOpen ? HUB_OPEN : HUB) * 2);
  }
  fg.nodeThreeObject((d) => {
    if (d.agg) { const s = hubObj(d.agg, d.agg.fam === open); s.userData.hub = true; return s; }
    const k = kindOf(d.kind), m = new THREE.Mesh(mat(k) && geoms[k], mats[k].lit); m.scale.setScalar(SIZE[k]); m.userData = { kind: k, shape: o.kinds[k].shape }; return m;
  });
  const lineObj = () => { const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(6), 3)); return new THREE.Line(g, LM.thin); };
  fg.linkThreeObject(lineObj).linkPositionUpdate((line, { start, end }) => {
    const p = line.geometry.attributes.position; p.setXYZ(0, start.x, start.y || 0, start.z || 0); p.setXYZ(1, end.x, end.y || 0, end.z || 0); p.needsUpdate = true;
    line.geometry.computeBoundingSphere(); if (line.material.isLineDashedMaterial) line.computeLineDistances(); return true;
  });

  /* the scene: datums kept by id, so a node keeps its place when the scene around it changes */
  let center = null, aggs = [], open = null, rg = {}, top = new Set(), totals = {}, sel = null, route = null, hover = null, hovLink = null, busyIds = new Set(), sig = '', dirty = true, edges = [], all = null;
  const data = new Map(), byId = (id) => data.get(id);
  const regionOf = (d) => { const r = REGION[kindOf(d.kind)] || [0, 0, 0]; return r.map((x) => x * SPAN); };
  // a node starts in its kind's region, jittered by its id, so the same graph always lands the same way
  const seed = (d) => { const r = regionOf(d); let h = 0; for (const ch of d.id) h = (Math.imul(31, h) + ch.charCodeAt(0)) | 0; ['x', 'y', 'z'].forEach((k, i) => { h = Math.imul(h ^ (h >>> 15), 2246822507) ^ i; d[k] = r[i] + ((h >>> 0) / 4294967296 - 0.5) * 8; }); };
  const strength = (d) => (d.id === center ? 0 : d.agg ? 0.2 : 0.14);
  fg.d3Force('center', null);
  fg.d3Force('x', forceX((d) => regionOf(d)[0]).strength(strength)).d3Force('y', forceY((d) => regionOf(d)[1]).strength(strength)).d3Force('z', forceZ((d) => regionOf(d)[2]).strength(strength));
  fg.d3Force('charge').strength((d) => (d.agg ? -160 : -60));
  fg.d3Force('link').distance((l) => (l.hub ? SPAN : 30)).strength((l) => (l.hub ? 0.15 : 0.03));

  let running = true, settledAt = 0;
  fg.onEngineTick(() => { running = true; }).onEngineStop(() => { running = false; settledAt = performance.now(); if (!userMoved) fit(); });
  const edgeClass = (l) => {
    if (l.hub) return 'hub';
    const e = l.e, a = idOf(l.source), b = idOf(l.target);
    if (route) return route.edges && route.edges.includes(e.id) ? 'route' : 'faint';
    if (e.unconfirmed) return 'unc'; // a role its latest filing does not confirm: never solid
    if ([sel, hover && hover.id].some((x) => x && x !== center && (a === x || b === x))) return 'hot';
    return LM[l.fam] ? l.fam : 'thin';
  };
  const idOf = (x) => (x && typeof x === 'object' ? x.id : x);

  /* names: CSS2D objects the renderer places on their points; the budget and the room are settled here after it */
  const labels = new Map(), famLabels = new Map(), widths = new Map(), layer = new THREE.Group(); fg.scene().add(layer);
  if (document.fonts) document.fonts.ready.then(() => { widths.clear(); dirty = true; });
  const short = (t, full) => full || t.length <= 26 ? t : t.slice(0, 24).trimEnd() + '…';
  const measure = (span) => { const k = span.className + '|' + span.textContent; if (!widths.has(k)) { const was = span.hidden; span.hidden = false; const x = [span.offsetWidth, span.offsetHeight]; span.hidden = was; if (!x[0]) return [span.textContent.length * 8, 24]; widths.set(k, x); } return widths.get(k); };
  const label = (map, key, make) => { let ob = map.get(key); if (!ob) { ob = new CSS2DObject(make()); ob.center.set(0, 0); layer.add(ob); map.set(key, ob); } return ob; };
  const drop = (map, key) => { const ob = map.get(key); if (ob) { layer.remove(ob); ob.element.remove(); map.delete(key); } };
  const V = new THREE.Vector3(), Rt = new THREE.Vector3();
  const posOf = (id) => { const d = byId(id); return d ? [d.x || 0, d.y || 0, d.z || 0] : [0, 0, 0]; };
  const famAt = (a) => { const p = posOf(a.id), r = Math.hypot(p[0], p[1], p[2]) || 1, k = (r + (a.fam === open ? HUB_OPEN : HUB) * 1.6) / r; return [p[0] * k, p[1] * k, p[2] * k]; };
  function sync() {
    // what should carry a name this frame, and where its point is
    const want = new Set([center, sel, hover && hover.id, ...(route ? route.nodes : []), ...busyIds, ...top].filter((id) => id && byId(id) && byId(id).live && !byId(id).agg));
    for (const id of [...labels.keys()]) if (!want.has(id)) drop(labels, id);
    for (const id of want) {
      const d = byId(id), ob = label(labels, id, () => { const s = document.createElement('span'); s.setAttribute('aria-hidden', 'true'); s.dataset.for = id; return s; }), s = ob.element; // a name is for the eye; the panel and the list say it to a screen reader
      const full = id === sel || (hover && hover.id === id) || busyIds.has(id), text = short(d.n.label, full) + (busyIds.has(id) ? ' · loading…' : '');
      const cls = 'gx-label' + (id === sel ? ' is-sel' : '') + (id === center ? ' is-centre' : '');
      if (s.className !== cls) s.className = cls; if (s.textContent !== text) s.textContent = text; s.style.opacity = route && !route.nodes.includes(id) ? 0.4 : 1;
      ob.position.set(d.x || 0, d.y || 0, d.z || 0);
    }
    // the families: a button each ("Holders · 53") just outside its ring; the open one's says how many are drawn
    for (const a of aggs) {
      const ob = label(famLabels, a.fam, () => { const s = document.createElement('span'); s.className = 'gx-fam'; return s; }), span = ob.element;
      const t = totals[a.fam], isOpen = a.fam === open, text = RINGS[a.fam].name + ' · ' + (isOpen && t && t.shown < t.total ? t.shown + ' of ' + t.total : a.count);
      if (span.dataset.text !== text + isOpen) {
        span.dataset.text = text + isOpen;
        const b = document.createElement('button'); b.type = 'button'; b.className = 'gx-fam-btn'; b.dataset.fam = a.fam; b.textContent = text; b.setAttribute('aria-expanded', String(isOpen));
        b.setAttribute('aria-label', (isOpen ? 'Fold ' : 'Open ') + RINGS[a.fam].name + ', ' + a.count); b.addEventListener('click', () => { act(); o.onFamily(a.fam); });
        span.replaceChildren(b);
        if (isOpen && t && t.shown < t.total) { const s = document.createElement('button'); s.type = 'button'; s.className = 'gx-ring-all'; s.textContent = 'show all'; s.addEventListener('click', () => { act(); o.onShowAll(a.fam); }); span.append(' · ', s); }
      }
      ob.position.fromArray(posOf(a.id));
    }
    for (const f of [...famLabels.keys()]) if (!aggs.some((a) => a.fam === f)) drop(famLabels, f);
  }
  // after the renderer has set each name on its point: each at the first free spot around it, in priority order; one
  // that has none is hidden unless it must be shown, and then it steps down until it is clear
  const proj = (p) => { V.set(p[0], p[1], p[2]).project(cam); return V.z < 1 ? [(V.x + 1) / 2 * canvas.clientWidth, (1 - V.y) / 2 * canvas.clientHeight] : null; };
  const px = (p, r) => { const c = proj(p); if (!c) return 6; Rt.set(1, 0, 0).applyQuaternion(cam.quaternion).multiplyScalar(r).add(V.set(p[0], p[1], p[2])); const e = proj(Rt.toArray()); return e ? Math.hypot(e[0] - c[0], e[1] - c[1]) : 6; };
  const reach = (d) => SIZE[kindOf(d.kind)] * (d.id === sel ? 1.5 : 0.95), hubR = (a) => (a.fam === open ? HUB_OPEN : HUB);
  let overlays = null;
  function place() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    // no name under the key or the zoom buttons (their boxes read again every 30 frames, after a resize or a toggle)
    if (!overlays || ticks % 30 === 0) { const cr = canvas.getBoundingClientRect(); overlays = [...host.querySelectorAll('.gx-keyfloat, .gx-zoom')].map((ov) => ov.getBoundingClientRect()).filter((k) => k.width).map((k) => [k.left - cr.left - 4, k.top - cr.top - 4, k.right - cr.left + 4, k.bottom - cr.top + 4]); }
    const placed = overlays.slice(), free = (b) => b[0] >= 0 && b[2] <= w && b[1] >= 0 && b[3] <= h && !placed.some((p) => b[0] < p[2] + 2 && b[2] + 2 > p[0] && b[1] < p[3] + 1 && b[3] + 1 > p[1]);
    const put = (span, x0, y0, [tw, H], must, dir, g = 8) => {
      const ray = Array.isArray(dir), left = ray ? dir[0] < 0 : dir === 'left', tries = [];
      if (ray) { const ax = x0 + dir[0] * (g + 1), ay = y0 + dir[1] * (g + 1); tries.push(Math.abs(dir[1]) > 0.85 ? [ax - tw / 2, dir[1] > 0 ? ay : ay - H] : [left ? ax - tw : ax, ay - H / 2]); }
      tries.push(...(left ? [[x0 - tw - g, y0 - H / 2], [x0 + g, y0 - H / 2]] : [[x0 + g, y0 - H / 2], [x0 - tw - g, y0 - H / 2]]), [x0 - tw / 2, y0 + g], [x0 - tw / 2, y0 - H - g]);
      let b = null;
      for (const [x, y] of tries) { const c = [Math.max(2, Math.min(w - tw - 2, x)), Math.max(2, Math.min(h - H - 2, y))], bb = [c[0], c[1], c[0] + tw, c[1] + H]; if (free(bb)) { b = bb; break; } }
      for (let k = 1; k < 24 && !b && must; k++) for (const [x, y] of tries) { for (const s of [1, -1]) { const xx = Math.max(2, Math.min(w - tw - 2, x)), yy = Math.max(2, Math.min(h - H - 2, y + s * k * (H + 2))), bb = [xx, yy, xx + tw, yy + H]; if (free(bb)) { b = bb; break; } } if (b) break; }
      span.hidden = !b; if (!b) return false;
      placed.push(b); span.style.transform = 'translate(' + Math.round(b[0]) + 'px,' + Math.round(b[1]) + 'px)'; return true;
    };
    // the rings and the nodes are in the way too: a name is never set on one
    const disc = (p, r) => { const c = proj(p), q = px(p, r); if (c) placed.push([c[0] - q, c[1] - q, c[0] + q, c[1] + q]); };
    for (const a of aggs) disc(posOf(a.id), hubR(a));
    for (const d of data.values()) if (d.n && d.live) disc(posOf(d.id), reach(d));
    const cpt = proj([0, 0, 0]) || [w / 2, h / 2], out = (pt) => { const dx = pt[0] - cpt[0], dy = pt[1] - cpt[1], m = Math.hypot(dx, dy) || 1; return [dx / m, dy / m]; };
    for (const a of aggs) { const ob = famLabels.get(a.fam); if (!ob) continue; const pt = proj(posOf(a.id)); if (!pt || ob.element.style.display === 'none') { ob.element.hidden = true; continue; } put(ob.element, pt[0], pt[1], measure(ob.element), true, out(pt), px(posOf(a.id), hubR(a)) + 4); }
    const done = new Set(), node = (id, must) => {
      if (!id || done.has(id)) return; const ob = labels.get(id), d = byId(id); if (!ob || !d) return; done.add(id);
      const pt = proj(posOf(id)); if (!pt || ob.element.style.display === 'none') { ob.element.hidden = true; return; }
      put(ob.element, pt[0], pt[1], measure(ob.element), must, id !== center && (rg[id] || {}).ring === open ? out(pt) : pt[0] < w / 2 ? 'left' : 'right', px(posOf(id), reach(d)) + 4);
    };
    node(center, true); node(sel, true); node(hover && hover.id, true);
    for (const id of route ? route.nodes : []) node(id, true);
    for (const id of busyIds) node(id, true);
    for (const id of top) node(id, false);
  }

  /* the camera: fitted so the graph, its rings and the families' names fill the canvas (clear of the open key),
     unless the reader has moved it; moved there smoothly, or at once with reduced motion */
  let userMoved = false, wantD = 0, lastAct = performance.now();
  const act = () => { lastAct = performance.now(); controls.autoRotate = false; };
  function fit() {
    const W = canvas.clientWidth || 800, H = canvas.clientHeight || 500, pts = [];
    const ext = (p, r) => { for (const ax of [0, 1, 2]) for (const s of [r, -r]) { const q = p.slice(); q[ax] += s; pts.push(q); } };
    for (const d of data.values()) if (d.live) ext(posOf(d.id), d.agg ? hubR(d.agg) * 1.2 : SIZE[kindOf(d.kind)] * (d.id === center ? 1.4 : 1));
    for (const a of aggs) pts.push(famAt(a));
    if (pts.length < 2) return;
    // the camera stays outside everything drawn, so no point is ever behind it while the distance is solved
    const rmax = Math.max(...pts.map((q) => V.set(q[0], q[1], q[2]).distanceTo(controls.target))) * 1.15 + 2;
    const lab = [0, 0], hl = 50 / H, dir = cam.position.clone().sub(controls.target).normalize(), save = cam.position.clone();
    for (const a of aggs) { const f = famLabels.get(a.fam), q = proj(famAt(a)); if (!q) continue; const side = q[0] < W / 2 ? 0 : 1; lab[side] = Math.max(lab[side], ((f ? measure(f.element)[0] : 120) + 12) * 2 / W); }
    const run = (R) => {
      const hw = (R[2] - R[0]) / W, hh = (R[3] - R[1]) / H, rx = (R[0] + R[2]) / W - 1, ry = 1 - (R[1] + R[3]) / H;
      const tx = Math.max(0.55 * hw, 0.86 * hw - (lab[0] + lab[1]) / 4), ty = 0.84 * hh; // names find their own room round their points
      let d = Math.max(save.distanceTo(controls.target) || 150, rmax * 1.5), cx = 0, cy = 0, e = 1, X = [0, 0, 0, 0];
      cam.clearViewOffset();
      for (let k = 0; k < 3; k++) {
        cam.position.copy(dir).multiplyScalar(d).add(controls.target); cam.lookAt(controls.target); cam.updateMatrixWorld(); cam.updateProjectionMatrix(); X = [1, 1, -1, -1];
        for (const t of pts) { V.set(t[0], t[1], t[2]).project(cam); X = [Math.min(X[0], V.x), Math.min(X[1], V.y), Math.max(X[2], V.x), Math.max(X[3], V.y)]; }
        e = Math.max(0.06, (X[2] - X[0]) / 2 / tx, (X[3] - X[1]) / 2 / ty); cx = (X[0] + X[2]) / 2 / e; cy = (X[1] + X[3]) / 2 / e;
        d = Math.min(800, Math.max(rmax, d * e));
      }
      const ox = rx - cx, oy = ry - cy; return { d, ox, oy, b: [X[0] / e + ox - lab[0], X[1] / e + oy - hl, X[2] / e + ox + lab[1], X[3] / e + oy + hl] };
    };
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
      if (z <= 0.55) { const right = [q.right - c.left + 8, 0, W, H], above = [0, 0, W, q.top - c.top - 8], m = (r) => Math.min(r[2] - r[0], r[3] - r[1]); f = run(m(right) >= m(above) ? right : above); }
    }
    cam.position.copy(save); cam.lookAt(controls.target); cam.updateMatrixWorld();
    if (f.ox || f.oy) cam.setViewOffset(W, H, -f.ox * W / 2, f.oy * H / 2, W, H); else cam.clearViewOffset();
    cam.updateProjectionMatrix(); wantD = f.d; if (o.reduce) { cam.position.copy(dir).multiplyScalar(f.d).add(controls.target); wantD = 0; }
  }
  // the reader moved the camera (a drag, a pinch, the wheel): a plain tap is not a move
  let engaged = false;
  controls.addEventListener('start', () => { engaged = true; act(); });
  controls.addEventListener('change', () => { if (engaged) { userMoved = true; wantD = 0; } });
  controls.addEventListener('end', () => { engaged = false; });

  /* the per-frame upkeep, after the WebGL frame and before the names are placed */
  let ticks = 0, slow = [], slowMs = 0, last = performance.now();
  function frame(scene, camera) {
    const now = performance.now(), dt = now - last; last = now; ticks++;
    // a phone that cannot keep up loses the glow: from the 10th frame, 60 frames or 1.5 s of them timed (whichever
    // comes first, so a very slow phone decides in seconds, not after 60 slow frames), their median over 22 ms
    if (phone() && bloom.enabled && ticks > 10 && slow) {
      slow.push(dt); slowMs += dt;
      if (slow.length >= 60 || (slowMs >= 1500 && slow.length >= 8)) { if (slow.sort((a, b) => a - b)[slow.length >> 1] > 22) bloom.enabled = false; slow = null; }
    }
    if (wantD) { const d = cam.position.distanceTo(controls.target), nd = d + (wantD - d) * 0.18; cam.position.sub(controls.target).setLength(nd).add(controls.target); if (Math.abs(wantD - nd) < 0.05) wantD = 0; }
    else if (running && !userMoved && ticks % 8 === 0) fit();
    // turn slowly only once settled and left alone for 5 s; the glow breathes the same way. Never with reduced motion
    controls.autoRotate = !o.reduce && !userMoved && !running && !hover && !route && document.activeElement !== canvas && now - Math.max(lastAct, settledAt) > 5000;
    bloom.strength = 0.9 * (o.reduce ? 1 : 1 + 0.12 * Math.sin(now / 640));
    if (canvas.style.touchAction !== 'pan-y') canvas.style.touchAction = 'pan-y'; // the controls ask for 'none': one finger up or down scrolls the page, a pinch zooms the graph
    if (dirty) restyle();
    const sd = sel && byId(sel); halo.visible = !!(sd && sd.live && !sd.agg);
    if (halo.visible) { halo.position.set(sd.x || 0, sd.y || 0, sd.z || 0); halo.scale.setScalar(SIZE[kindOf(sd.kind)] * 2.9); }
    sync(); css2d.render(scene, camera); place();
  }
  function restyle() {
    dirty = false; const keep = new Set(route ? route.nodes : []);
    for (const d of data.values()) {
      const ob = d.__threeObj; if (!ob) continue;
      if (!d.agg) ob.material = route && !keep.has(d.id) ? mats[kindOf(d.kind)].dim : mats[kindOf(d.kind)].lit;
    }
    for (const l of fg.graphData().links) { const ln = l.__lineObj; if (!ln) continue; const m = LM[edgeClass(l)]; if (ln.material !== m) { ln.material = m; if (m.isLineDashedMaterial) ln.computeLineDistances(); } }
  }

  /* picking, hover and the edge's filing under the pointer */
  let ptr = [0, 0];
  host.addEventListener('pointermove', (e) => { const r = canvas.getBoundingClientRect(); ptr = [e.clientX - r.left, e.clientY - r.top]; if (hovLink) o.onHoverEdge(hovLink, ptr[0], ptr[1]); }, { passive: true });
  fg.onNodeHover((d) => { const n = d && !d.agg ? d : null; if ((n && n.id) !== (hover && hover.id)) { hover = n; dirty = true; } })
    .onLinkHover((l) => { hovLink = l && l.e ? l.e : null; o.onHoverEdge(hovLink, ptr[0], ptr[1]); })
    .onNodeClick((d) => { act(); if (d.agg) o.onFamily(d.agg.fam); else o.onPick(d.id); })
    .onNodeDragEnd(() => act());
  canvas.addEventListener('pointerleave', () => { if (hover) { hover = null; dirty = true; } hovLink = null; o.onHoverEdge(null); });
  // a finger that lands on a family's name (a button over the canvas) still joins a turn or a pinch: its pointer is
  // handed to the controls; once it has moved or joined a pinch, the click it would end in is swallowed. A mouse on a
  // name stays a plain click, and Enter or Space on one is never swallowed
  let nameDown = null, swallow = false, swallowAt = 0;
  const onName = (e) => e.pointerType !== 'mouse' && e.target !== canvas && e.target.closest && e.target.closest('.gx-labels button');
  host.addEventListener('pointerdown', (e) => { if (!onName(e)) { if (e.target === canvas) act(); return; } act(); if (!controls._pointers.length) swallow = false; nameDown = [e.clientX, e.clientY]; controls._onPointerDown(e); if (controls._pointers.length > 1) swallow = true; }, true);
  host.addEventListener('pointermove', (e) => { if (!onName(e) || !controls._pointers.includes(e.pointerId)) return; if (nameDown && Math.hypot(e.clientX - nameDown[0], e.clientY - nameDown[1]) >= 5) swallow = true; controls._onPointerMove(e); }, true);
  host.addEventListener('pointerup', (e) => { if (!onName(e) || !controls._pointers.includes(e.pointerId)) return; controls._onPointerUp(e); if (!controls._pointers.length) { nameDown = null; swallowAt = performance.now(); } }, true);
  host.addEventListener('click', (e) => { if (swallow && performance.now() - swallowAt < 500 && e.target.closest && e.target.closest('.gx-labels button')) { e.preventDefault(); e.stopPropagation(); } swallow = false; }, true);
  host.addEventListener('wheel', () => act(), { passive: true, capture: true });
  const orbit = (dAz, dPol) => { const off = cam.position.clone().sub(controls.target), s = new THREE.Spherical().setFromVector3(off); s.theta += dAz; s.phi = Math.max(0.15, Math.min(Math.PI - 0.15, s.phi + dPol)); cam.position.setFromSpherical(s).add(controls.target); cam.lookAt(controls.target); };
  const zoomBy = (f) => { userMoved = true; act(); wantD = Math.max(controls.minDistance, Math.min(controls.maxDistance, (wantD || cam.position.distanceTo(controls.target)) * f)); if (o.reduce) { cam.position.sub(controls.target).setLength(wantD).add(controls.target); wantD = 0; } };
  canvas.addEventListener('keydown', (e) => {
    const k = e.key;
    if (k === 'ArrowLeft') orbit(-0.15, 0); else if (k === 'ArrowRight') orbit(0.15, 0); else if (k === 'ArrowUp') orbit(0, -0.12); else if (k === 'ArrowDown') orbit(0, 0.12);
    else if (k === '+' || k === '=') zoomBy(0.85); else if (k === '-') zoomBy(1.18);
    else if (k === ']' || k === '[') { const order = [...data.values()].filter((d) => d.live && !d.agg).sort((a, b) => (a.id === center ? -1 : b.id === center ? 1 : a.n.label.localeCompare(b.n.label))); const i = order.findIndex((d) => d.id === sel); const nx = order[(i + (k === ']' ? 1 : order.length - 1)) % order.length]; if (nx) o.onPick(nx.id); }
    else return;
    userMoved = true; act(); e.preventDefault();
  });

  /* size, resize, a lost context */
  const resize = () => { overlays = null; const w = host.clientWidth, h = host.clientHeight; if (!w || !h) return; gl.setPixelRatio(pr()); composer.setPixelRatio(pr()); fg.width(w).height(h); bloom.setSize(w * pr(), h * pr()); if (!userMoved) setTimeout(fit, 10); };
  const ro = new ResizeObserver(resize); ro.observe(host); resize();
  host.addEventListener('toggle', (e) => { overlays = null; if (e.target.id === 'gx-key' && !userMoved) setTimeout(fit, 10); }, true); // the key opened or closed: refit round it
  canvas.addEventListener('webglcontextlost', (e) => { e.preventDefault(); if (o.onLost) o.onLost(); });

  // for the checks: every node's and ring's box on the screen as drawn, each node's drawn shape, colour, size and glow,
  // and the view's state (glow, pixel ratio, turning, breathing)
  canvas.gxBoxes = () => {
    const c = canvas.getBoundingClientRect(), b = (p, r) => { const q = proj(p) || [-1e4, -1e4], s = px(p, r); return { left: q[0] - s + c.left, right: q[0] + s + c.left, top: q[1] - s + c.top, bottom: q[1] + s + c.top }; };
    return [...data.values()].filter((d) => d.live && !d.agg).map((d) => Object.assign(b(posOf(d.id), SIZE[kindOf(d.kind)] * 0.95), { id: d.id })).concat(aggs.map((a) => b(posOf(a.id), hubR(a))));
  };
  canvas.gxNodes = () => [...data.values()].filter((d) => d.live && !d.agg && d.__threeObj).map((d) => { const m = d.__threeObj, g = m.geometry; return { id: d.id, kind: d.kind, degree: d.n.shown_edges || 0, geometry: g.type, segments: g.parameters.radialSegments || 0, color: '#' + m.material.color.getHexString(THREE.SRGBColorSpace), size: m.scale.x, glow: m.material.emissiveIntensity }; });
  Object.defineProperty(canvas, 'gx3d', { get: () => ({ three: THREE.REVISION, bloom: bloom.enabled, bloomStrength: bloom.strength, pixelRatio: gl.getPixelRatio(), autoRotate: controls.autoRotate, breathing: !o.reduce && bloom.enabled, settling: running, userMoved }) });

  ready = true;
  return {
    own: true, // its own layout: graph.js sends nothing to the layout worker
    set(ns, es, _pos, meta) {
      center = meta.center; totals = meta.totals || {}; aggs = meta.aggs || []; open = meta.open; rg = meta.rg || {}; top = new Set(meta.top || []); edges = es;
      for (const d of data.values()) d.live = false;
      const nodes = [];
      for (const n of ns) { let d = byId(n.id); if (!d) { d = { id: n.id, kind: n.kind }; data.set(n.id, d); seed(d); } d.n = n; d.kind = n.kind; d.agg = null; d.live = true; nodes.push(d); }
      for (const a of aggs) { let d = byId(a.id); if (!d) { d = { id: a.id, kind: a.kind }; data.set(a.id, d); seed(d); } d.agg = a; d.kind = a.kind; d.n = null; d.live = true; nodes.push(d); }
      const c = byId(center); if (c) { c.fx = c.fy = c.fz = 0; c.x = c.y = c.z = 0; }
      for (const d of data.values()) if (d.id !== center) { delete d.fx; delete d.fy; delete d.fz; }
      const links = aggs.filter((a) => a.fam !== open && c).map((a) => ({ id: 'hub:' + a.fam, source: center, target: a.id, hub: true }))
        .concat(es.map((e) => ({ id: e.id, source: e.source, target: e.target, e, fam: FAMILY[e.kind] })));
      const s = nodes.map((d) => d.id + (d.agg ? (d.agg.fam === open ? '+' : '-') + d.agg.count : '')).join() + '|' + links.map((l) => l.id).join() + '|' + open;
      if (s !== sig) { sig = s; running = true; fg.graphData({ nodes, links }); if (!userMoved) setTimeout(fit, 30); }
      all = (meta && meta.all) || { nodes: ns.length, edges: es.length }; const pl = (k, w) => k + ' ' + w + (k === 1 ? '' : 's');
      canvas.setAttribute('aria-label', 'Graph of ' + pl(all.nodes, 'node') + ' and ' + pl(all.edges, 'connection') + ', by family: ' + aggs.map((a) => RINGS[a.fam].name + ' ' + a.count).join(', ') + '. Drawn now: ' + pl(ns.length, 'node') + (open ? ', with ' + RINGS[open].name + ' open' : ' and the families folded') + '. The family buttons open each one; the list view has everything as tables. Arrow keys turn the view; [ and ] step through the nodes.');
      dirty = true; act();
    },
    positions() {}, // the worker's flat layout is not used here
    select(id) { sel = id; dirty = true; },
    route(r) { route = r; dirty = true; act(); },
    busy(id, on) { on ? busyIds.add(id) : busyIds.delete(id); },
    refit() { userMoved = false; act(); fit(); },
    zoom(f) { zoomBy(f); }, // f < 1 comes closer
    pause() { fg.pauseAnimation(); },
    resume() { fg.resumeAnimation(); },
    destroy() { ro.disconnect(); fg.pauseAnimation(); for (const m of [labels, famLabels]) for (const k of [...m.keys()]) drop(m, k); try { fg._destructor(); gl.dispose(); } catch (e) { /* already gone */ } root.remove(); o.labels.replaceChildren(); }
  };
}
