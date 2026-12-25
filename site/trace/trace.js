/* The home hero's filing sheet (owner and PM, 22 Dec 2026). One company's income statement, as its 10-K filed
   it in XBRL, set as a Provenance statement sheet on a dark desk under one lamp. As the visitor scrolls, the
   Revenue line curls up off the sheet, a thread of lamplight traces it from its slot, and it lands in the
   record card, which opens where the thread ends; then the call that serves the same figure. Scrolling back
   plays it backwards.
   Loaded only by the home page's loader (index.html), with dynamic import(), when <html> carries tr-on (a
   capable browser, no Save-Data, not yet scrolled). Every figure on the sheet comes from
   /v1/companies/{cik}/statements/income (the demo key, one request); nothing is drawn that the API did not
   return, and a derived line is left off. The plain hero (the record card, the pick, the call) is the page's
   own HTML and never waits for this file. Class names start tr-. */

// every word this section shows, in one place
const CONTENT = {
  sheetTitle: 'Income statement',
  sheetUnit: 'USD millions, except per-share figures (in dollars), as filed',
  sheetFoot: 'Provenance statement sheet · figures from the 10-K’s XBRL',
  caption: (name, fy) => name + ', ' + fy + ': drawn from its 10-K’s XBRL. ',
  open: 'Open the 10-K on sec.gov',
  rows: 9, // statement lines set on the sheet, Revenue first
};
const THREE_URL = '/vendor/three/0.187.0/three.module.js';
const ARCHIVE = /^https:\/\/www\.sec\.gov\/Archives\//;
const BEATS = 4, TAIL = 0.14; // four stops, then the last one holds for the track's last 14% before the page moves on
const PAPER = '#efeae0', INK = '#1b1e22', DESK = 0x141719; // the desk is the page's own ground (--bg)

// the statement, as the API serves it: the latest annual column, filed lines only, Revenue first
async function statement(cik, name) {
  const r = await fetch('/v1/companies/' + cik + '/statements/income?period=annual&periods=2', { headers: { Accept: 'application/json', 'X-API-Key': 'demo' } });
  if (!r.ok) throw new Error('statement ' + r.status);
  const b = await r.json(), col = (b.columns || []).slice(-1)[0];
  if (!col || (b.reporting_currency || 'USD') !== 'USD') throw new Error('no USD annual column');
  const lines = [];
  for (const row of b.rows || []) {
    const c = (row.cells || []).find((x) => x.column === col.key && x.value != null);
    if (!c || row.derived || c.derived) continue; // filed figures only: a derived line is ours, not the filing's
    const v = Math.abs(c.value), money = row.unit_kind === 'currency';
    const t = money ? Math.round(v / 1e6).toLocaleString('en-US') : row.unit_kind === 'per_share' ? v.toFixed(2) : v.toLocaleString('en-US');
    lines.push({ metric: row.metric, label: row.label, text: c.value < 0 ? '(' + t + ')' : t, cell: c });
  }
  const rev = lines.find((l) => l.metric === 'revenue');
  if (!rev || !ARCHIVE.test(rev.cell.source_url || '')) throw new Error('no revenue line with its filing');
  return { name, fy: col.period_label || col.key, lines: [rev, ...lines.filter((l) => l !== rev).slice(0, CONTENT.rows - 1)], revenue: rev.cell };
}

// the sheet and the strip, on canvases in the site's faces. The strip is the Revenue line, cut out of the
// sheet, so the sheet keeps an empty slot where it was.
function draw(st, faces) {
  const W = 1024, H = Math.round(W * 11 / 8.5), pad = 84, rowH = 74, top = 330;
  const sheet = document.createElement('canvas'); sheet.width = W; sheet.height = H;
  const g = sheet.getContext('2d');
  g.fillStyle = PAPER; g.fillRect(0, 0, W, H);
  // paper is never flat: a faint grain and a soft fall-off to its edges
  for (let i = 0; i < 2600; i++) { g.fillStyle = 'rgba(80,70,50,' + (Math.random() * 0.035) + ')'; g.fillRect(Math.random() * W, Math.random() * H, 2, 2); }
  const vg = g.createRadialGradient(W * 0.4, H * 0.35, H * 0.2, W / 2, H / 2, H * 0.8); vg.addColorStop(0, 'rgba(0,0,0,0)'); vg.addColorStop(1, 'rgba(60,50,30,0.10)');
  g.fillStyle = vg; g.fillRect(0, 0, W, H);
  g.fillStyle = INK;
  g.font = '800 54px ' + faces.face; g.fillText(st.name, pad, 150);
  g.font = '600 34px ' + faces.face; g.fillText(CONTENT.sheetTitle + ' · ' + st.fy, pad, 212);
  g.fillStyle = '#4f555c'; g.font = '400 25px ' + faces.mono; g.fillText(CONTENT.sheetUnit, pad, 258);
  g.strokeStyle = INK; g.lineWidth = 3; g.beginPath(); g.moveTo(pad, 290); g.lineTo(W - pad, 290); g.stroke();
  // each label is tied to its own figure by a dotted leader, and every other row is banded, so a label never reads
  // across to the next row's figure (PM, 22 Dec)
  const line = (gc, l, y, x0) => {
    gc.fillStyle = INK; gc.font = '500 30px ' + faces.face; gc.fillText(l.label, x0, y);
    const a = x0 + gc.measureText(l.label).width + 14;
    gc.font = '500 30px ' + faces.mono; gc.textAlign = 'right'; gc.fillText(l.text, x0 + W - 2 * pad, y); gc.textAlign = 'left';
    const b = x0 + W - 2 * pad - gc.measureText(l.text).width - 14;
    gc.fillStyle = 'rgba(27,30,34,0.42)';
    for (let x = a; x < b; x += 13) { gc.beginPath(); gc.arc(x, y - 8, 2, 0, 7); gc.fill(); }
  };
  st.lines.forEach((l, i) => {
    const y = top + i * rowH;
    if (i % 2 === 0 && i) { g.fillStyle = 'rgba(27,30,34,0.045)'; g.fillRect(pad - 12, y, W - 2 * pad + 24, rowH); }
    if (i) line(g, l, y + 46, pad); // the Revenue line (i = 0) is on the strip, not the sheet
    g.strokeStyle = '#cdc5b6'; g.lineWidth = 1.5; g.beginPath(); g.moveTo(pad, y + rowH); g.lineTo(W - pad, y + rowH); g.stroke();
  });
  // the slot: the shade of a cut, a hair darker at its edges
  g.fillStyle = 'rgba(27,30,34,0.08)'; g.fillRect(pad - 12, top + 2, W - 2 * pad + 24, rowH - 4);
  g.strokeStyle = 'rgba(27,30,34,0.22)'; g.lineWidth = 1; g.strokeRect(pad - 12, top + 2, W - 2 * pad + 24, rowH - 4);
  g.fillStyle = '#5b6168'; g.font = '400 22px ' + faces.mono;
  g.fillText(st.revenue.form_type + ' filed ' + st.revenue.filed_date + ' · accession ' + st.revenue.accession_number, pad, H - 120);
  g.fillText(CONTENT.sheetFoot, pad, H - 84);
  const strip = document.createElement('canvas'); strip.width = W - 2 * pad + 24; strip.height = rowH - 4;
  const s = strip.getContext('2d');
  s.fillStyle = '#f6f2e9'; s.fillRect(0, 0, strip.width, strip.height);
  line(s, st.lines[0], 46, 12);
  // rows: where each sheet line's label starts and its figure ends, in the sheet's own 0..1, for the pairing check
  const rows = st.lines.map((l, i) => ({ y: (top + i * rowH + 38) / H, a: pad / W, b: (W - pad) / W })).slice(1);
  return { sheet, strip, rows, slot: { x: (pad - 12) / W, y: (top + 2) / H, w: (W - 2 * pad + 24) / W, h: (rowH - 4) / H } };
}

// keyframes, one per beat, set from the page's own layout (L, in the stage's pixels) so the sheet keeps its place
// beside the copy and the card at any width. The sheet's centre (cx, cy) and width (w) in pixels, its tilt (rx: back
// toward the desk; never turned in its own plane, so its rows stay level and each label stays on its figure's line),
// how far each part of the move has gone, the headline's step back (hl), the lamp (1 full) and the caption (1 shown).
const K = (o) => Object.assign({ ry: 0, rz: 0, curl: 0, lift: 0, thread: 0, fly: 0, card: 0, rows: 0, code: 0, hl: 0, lamp: 1, cap: 1 }, o);
const SHOTS = {
  // desktop: the sheet lies in the record's column under the caption, its Revenue line curls up and lifts, then it
  // slides into the space between the copy and the column, its right edge under the card, as the card opens where
  // the strip lands: a short thread from the slot to the figure. There its foot ends above the card's foot, so the
  // call under the card ("The same figure from the API:", the code, Copy) stands on the desk, never on the paper
  // (owner, 24 Dec, F-139: at 1440 the sheet had grown with the room beside the copy and its foot lay under that
  // line). Tilted back 0.3 and seen from the lens, the sheet's foot lies about 0.65 w below its centre (centre at
  // 0.62 w under the card's top + 24): 1.3 w in all, with 8 px for the lens and 16 px of desk left above the foot.
  wide(L) {
    const w0 = L.colW * 0.9, top0 = L.cardTop + L.capH + 10, h0 = w0 * 11 / 8.5;
    const fit = (L.cardBot - L.cardTop - 24 - 8 - 16) / 1.3;
    const room = L.colL - L.copyR - 20, w2 = Math.max(120, Math.min(L.colW * 0.7, room + L.colW * 0.16, fit));
    // where the room is narrower than the smallest sheet, it slides further under the card rather than onto the
    // copy's line ends (F-140, 24 Dec: at 1024 the 120 px floor laid it over "for the" and "filing it"); and where
    // that would leave only a sliver of paper at the card's edge (under 32 px), it goes under the card whole
    let x2 = Math.max(L.colL + L.colW * 0.16 - w2 / 2, L.copyR + 20 + w2 / 2);
    if (L.colL - (x2 - w2 / 2) < 32) x2 = L.colL + w2 / 2;
    const at0 = { cx: L.colL + L.colW / 2, cy: top0 + h0 * 0.42, w: w0, rx: -0.42 };
    return [
      K(at0),
      K({ ...at0, curl: 1, lift: 1, thread: 1, hl: 1 }), // the sheet holds still under the caption while its line lifts
      K({ cx: x2, cy: L.cardTop + 24 + w2 * 0.62, w: w2, rx: -0.3, curl: 1, lift: 1, thread: 1, fly: 1, card: 1, rows: 1, cap: 0, hl: 0.25 }),
      K({ cx: x2, cy: L.cardTop + 24 + w2 * 0.62, w: w2, rx: -0.3, curl: 1, lift: 1, thread: 1, fly: 1, card: 1, rows: 1, code: 1, cap: 0 }),
    ];
  },
  // phone: one thing at a time. The sheet fills the width under the caption; once the strip has landed it folds
  // away, down and out with the light, and the card has the screen.
  phone(L) {
    const w0 = L.colW * 0.9, top0 = L.cardTop + L.capH + 8, h0 = w0 * 11 / 8.5;
    const at0 = { cx: L.colL + L.colW / 2, cy: top0 + h0 * 0.42, w: w0, rx: -0.36 };
    const away = { cx: L.colL + L.colW / 2, cy: L.H + h0 * 0.7, w: w0, rx: -1.45, curl: 1, lift: 1, thread: 1, fly: 1, card: 1, rows: 1, lamp: 0.25, cap: 0 };
    return [
      K(at0),
      K({ ...at0, curl: 1, lift: 1, thread: 1 }),
      K(away),
      K({ ...away, code: 1 }),
    ];
  },
};
const ease = (t) => t * t * (3 - 2 * t);
const clamp01 = (v) => Math.min(1, Math.max(0, v));
// where the journey is at progress p: each beat holds still for the first and last fifth of its stretch, and the
// last beat holds through the tail, so the card and the call stay a moment before the page moves on
function at(shots, p) {
  const j = clamp01(p / (1 - TAIL));
  const b = Math.min(BEATS - 1.0001, j * (BEATS - 1)), i = Math.floor(b), f = ease(clamp01((b - i - 0.2) / 0.6));
  const A = shots[i], B = shots[i + 1], o = {};
  for (const k in A) o[k] = A[k] + (B[k] - A[k]) * f;
  return o;
}

export async function mount(o) {
  const { hero, live, layer, stage, card, value, code } = o;
  const THREE = await import(THREE_URL);
  const css = getComputedStyle(document.documentElement);
  const faces = { face: css.getPropertyValue('--face').trim() || 'sans-serif', mono: css.getPropertyValue('--mono').trim() || 'monospace' };
  // the faces the sheet is set in, loaded before it is drawn (the home page itself may not use them yet)
  if (document.fonts) await Promise.all(['800 54px', '600 34px', '500 30px'].map((f) => document.fonts.load(f + ' ' + faces.face))
    .concat(['400 25px', '500 30px'].map((f) => document.fonts.load(f + ' ' + faces.mono)))).catch(() => {});

  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, powerPreference: 'low-power' });
  if (!renderer.getContext()) throw new Error('no WebGL');
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  const canvas = renderer.domElement; canvas.className = 'tr-canvas'; canvas.setAttribute('aria-hidden', 'true');
  const scene = new THREE.Scene(); scene.background = new THREE.Color(DESK);
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 100); camera.position.set(0, 0, 12);
  const disposables = [];
  const track = (x) => { disposables.push(x); return x; };

  // the desk: the page's ground (its emissive is --bg, untouched by tone mapping, so where no light falls it is
  // the page itself), lit only where the lamp falls, so the light pool reaches past the column
  const desk = new THREE.Mesh(track(new THREE.PlaneGeometry(60, 40)), track(new THREE.MeshStandardMaterial({ color: 0x24221e, emissive: DESK, roughness: 0.85, metalness: 0, toneMapped: false })));
  desk.position.z = -1.2; desk.receiveShadow = true; scene.add(desk);
  scene.add(new THREE.AmbientLight(0xdfe6ee, 0.3));
  const lamp = new THREE.SpotLight(0xffd9a3, 300, 40, 0.5, 0.95, 1.5); // one warm desk lamp, upper left
  lamp.position.set(-6, 7, 9); lamp.castShadow = true; lamp.shadow.mapSize.set(1024, 1024); lamp.shadow.radius = 6; lamp.shadow.bias = -0.0004;
  scene.add(lamp); scene.add(lamp.target);

  const sheetGroup = new THREE.Group(); scene.add(sheetGroup);
  const pose2 = new THREE.Group(); scene.add(pose2); // the sheet as it stood at beat 2: where the strip took off
  const paperMat = (t) => track(new THREE.MeshStandardMaterial({ map: t, roughness: 0.9, metalness: 0, side: THREE.DoubleSide }));
  const tex = (c) => { const t = track(new THREE.CanvasTexture(c)); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = renderer.capabilities.getMaxAnisotropy(); return t; };
  const SH = 1, SW = SH * 8.5 / 11; // the sheet in its own units: 1 tall
  let sheet = null, strip = null, slot = null, stripBase = null, st = null, rows = [];

  // the thread: a bright core in a soft sleeve of the same light, along a lifted arc; drawn out from the slot
  const coreMat = track(new THREE.MeshBasicMaterial({ color: 0xffe2a6, toneMapped: false }));
  const glowMat = track(new THREE.MeshBasicMaterial({ color: 0xffc766, transparent: true, opacity: 0.22, depthWrite: false, toneMapped: false, blending: THREE.AdditiveBlending }));
  let core = null, glow = null;
  const tube = (old, mat, curve, r, grow) => {
    if (old) { scene.remove(old); old.geometry.dispose(); }
    if (grow <= 0.001) return null;
    const geo = new THREE.TubeGeometry(curve, 72, r, 8, false);
    geo.setDrawRange(0, Math.ceil(geo.index.count * grow / 6) * 6);
    const m = new THREE.Mesh(geo, mat); m.renderOrder = 3; scene.add(m); return m;
  };

  const cap = document.getElementById('tr-cap') || document.createElement('p'); // its place is in the page's HTML
  async function load(cik, name) {
    st = await statement(cik, name);
    const d = draw(st, faces);
    if (sheet) { sheetGroup.remove(sheet, strip); sheet.geometry.dispose(); strip.geometry.dispose(); }
    const sg = new THREE.PlaneGeometry(SW, SH, 24, 24), sp = sg.attributes.position;
    for (let i = 0; i < sp.count; i++) {
      const u = sp.getX(i) / (SW / 2), v = -sp.getY(i) / (SH / 2), c = Math.max(0, (u + v) / 2 - 0.55); // c: toward the lower right corner
      sp.setZ(i, 0.012 * u * u + 0.09 * c * c);
    }
    sg.computeVertexNormals();
    sheet = new THREE.Mesh(sg, paperMat(tex(d.sheet))); sheet.castShadow = true; // only the desk takes shadows: the lifted strip's would lie on the sheet as a dark stroke
    slot = d.slot; rows = d.rows;
    const geo = new THREE.PlaneGeometry(SW * slot.w, SH * slot.h, 48, 1); stripBase = geo.attributes.position.array.slice();
    strip = new THREE.Mesh(geo, paperMat(tex(d.strip))); strip.castShadow = true;
    strip.userData.home = new THREE.Vector3(-SW / 2 + SW * (slot.x + slot.w / 2), SH / 2 - SH * (slot.y + slot.h / 2), 0.016); // just above the bowed sheet
    sheetGroup.add(sheet, strip);
    // what the sheet's Revenue line is, as the API served it, for the page's checks: it must be the card's figure
    Object.assign(hero.dataset, { trValue: String(st.revenue.value), trAccession: st.revenue.accession_number || '', trTag: (st.revenue.source_taxonomy ? st.revenue.source_taxonomy + ':' : '') + (st.revenue.source_tag || '') });
    cap.replaceChildren(CONTENT.caption(st.name, st.fy));
    const a = document.createElement('a'); a.href = st.revenue.source_url; a.target = '_blank'; a.rel = 'noopener'; a.textContent = CONTENT.open;
    cap.append(a);
    dirty = true; if (W > 1) render(progress);
  }

  // where the canvas lives: behind the whole hero on desktop (the layer, inside the sticky grid), behind the
  // record's stage on a phone; and what sticks: the grid on desktop, the stage on a phone
  let phone = null, host = null, W = 1, H = 1, frustH = 1, dirty = true, drawn = -1;
  const grid = layer.parentElement, copy = hero.querySelector('.hero-copy');
  const wrap = () => (phone ? live : hero), pin = () => (phone ? stage : grid);
  // on a phone the stage is pinned under the header and can be taller than the screen below it. As the call opens, the
  // stage's rows rise by what is missing, but by whole rows only (the heading, or the heading and the picks) and never
  // past the card: nothing stands half under the header, the card's name and figure stay on screen, and a call that
  // still does not fit runs under the screen's lower edge, where the page's own scroll brings it in once the stage
  // leaves. As the stage leaves, the lift unwinds by as much as it has moved, so the rows hold still until then
  // (F-145, 25 Dec: the heading was cut at 390 x 844, the card's name and figure hidden at 375 x 667; checked by #trace-head)
  const head = stage.querySelector('figcaption'), picks = stage.querySelector('.pick');
  const lift = () => {
    const at = parseFloat(getComputedStyle(stage).top) || 0, over = stage.offsetHeight - (innerHeight - at);
    if (over <= 0 || !head || !picks) return 0;
    const to = over <= head.offsetTop + head.offsetHeight ? head.offsetTop + head.offsetHeight : picks.offsetTop + picks.offsetHeight;
    return Math.min(to, Math.max(0, to - (at - stage.getBoundingClientRect().top)));
  };
  // the page's layout in the stage's pixels: the record's column, the card's top and foot, the caption's height, and on
  // desktop the right edge of the copy's text (its lines, not its boxes), which the sheet never crosses
  function layout() {
    const s = host.getBoundingClientRect(), c = stage.getBoundingClientRect(), up = phone ? parseFloat(hero.style.getPropertyValue('--tr-up')) || 0 : 0;
    const L = { W, H, colL: c.left - s.left, colW: c.width, cardTop: card.getBoundingClientRect().top - s.top + up, cardBot: card.getBoundingClientRect().bottom - s.top + up, capH: cap.offsetHeight, copyR: 0 };
    if (!phone && copy) {
      const shift = new DOMMatrix(getComputedStyle(copy).transform).m41 || 0, rg = document.createRange();
      const tw = document.createTreeWalker(copy, NodeFilter.SHOW_TEXT);
      for (let n = tw.nextNode(); n; n = tw.nextNode()) { if (!n.data.trim()) continue; rg.selectNodeContents(n); for (const r of rg.getClientRects()) L.copyR = Math.max(L.copyR, r.right - shift - s.left); }
      for (const b of copy.querySelectorAll('.button')) L.copyR = Math.max(L.copyR, b.getBoundingClientRect().right - shift - s.left);
    }
    return L;
  }
  function place() {
    const p = innerWidth <= 1000;
    if (p !== phone) { phone = p; host = phone ? stage : layer; host.prepend(canvas); }
    const r = host.getBoundingClientRect(); W = Math.max(1, r.width); H = Math.max(1, r.height);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, innerWidth < 500 ? 1.5 : 2));
    renderer.setSize(W, H, false); camera.aspect = W / H; camera.updateProjectionMatrix();
    frustH = 2 * camera.position.z * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    dirty = true;
  }
  // a DOM element's point (ax across it) in the world, at depth z
  const domAt = (el, z, ax = 0.5, ay = 0.5) => {
    const s = host.getBoundingClientRect(), r = el.getBoundingClientRect();
    const nx = ((r.left + r.width * ax) - s.left) / W * 2 - 1, ny = -(((r.top + r.height * ay) - s.top) / H * 2 - 1);
    const h = 2 * (camera.position.z - z) * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    return new THREE.Vector3(nx * h * camera.aspect / 2, ny * h / 2, z);
  };

  // the curl: the strip peels from its left end, the paper bending up around a fold that runs right
  function curl(k) {
    const p = strip.geometry.attributes.position, a = p.array, w = SW * slot.w;
    for (let i = 0; i < a.length; i += 3) {
      const x = stripBase[i], u = (x + w / 2) / w, t = clamp01((k - u * 0.8) / 0.55);
      const ang = t * 1.25, R = w * 0.32;
      a[i] = x - (1 - Math.cos(ang)) * R * 0.3; a[i + 2] = Math.sin(ang) * R * t;
    }
    p.needsUpdate = true; strip.geometry.computeVertexNormals();
  }

  let progress = 0, last = 0, visible = false, running = false, fresh = true, raf = 0;
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const target = () => {
    const r = wrap().getBoundingClientRect(), top = parseFloat(getComputedStyle(pin()).top) || 0;
    return clamp01((top - r.top) / Math.max(1, r.height - pin().offsetHeight));
  };
  function frame(now) {
    if (!visible) { running = false; raf = 0; return; }
    const t = target(), dt = Math.min(0.05, Math.max(0, (now - last) / 1000)); last = now;
    if (reduced.matches) progress = Math.round(t * (BEATS - 1)) / (BEATS - 1); // clear, instant steps
    else if (fresh) progress = t; else progress += (t - progress) * (1 - Math.exp(-6 * dt));
    fresh = false;
    if (dirty || Math.abs(progress - drawn) > 1e-4) render(progress); // a still page costs no frames
    raf = requestAnimationFrame(frame);
  }
  function render(p) {
    if (!sheet) return;
    drawn = p; dirty = false;
    const shots = (phone ? SHOTS.phone : SHOTS.wide)(layout()), k = at(shots, p), u = frustH / H;
    const pose = (g, q) => { g.position.set((q.cx - W / 2) * u, -(q.cy - H / 2) * u, 0); g.scale.setScalar(q.w * u / SW); g.rotation.set(q.rx, q.ry, q.rz); g.updateMatrixWorld(true); };
    pose(sheetGroup, k);
    curl(k.curl);
    // the strip: off its slot and up toward the lamp and the lens, then flown to the card's figure
    const home = strip.userData.home, lifted = new THREE.Vector3(home.x + 0.02, home.y - 0.02, 0.24);
    const local = home.clone().lerp(lifted, ease(k.lift));
    strip.position.copy(local); strip.scale.setScalar(1 + 0.05 * k.lift); strip.rotation.set(-k.rx * 0.55 * k.lift, -k.ry * k.lift, -k.rz * k.lift);
    const toW = domAt(value, 2.0, 0.5);
    if (k.fly > 0) {
      pose(pose2, shots[1]); // where the strip took off
      const fromW = pose2.localToWorld(lifted.clone()), f = ease(k.fly);
      const mid = fromW.clone().lerp(toW, 0.5); mid.z += 1.2;
      const pos = new THREE.QuadraticBezierCurve3(fromW, mid, toW).getPoint(f);
      strip.position.copy(sheetGroup.worldToLocal(pos)); strip.scale.setScalar((1 + 0.05 * k.lift) * (1 - 0.5 * f));
      strip.rotation.set(-k.rx * (0.55 + 0.45 * f), -k.ry, -k.rz);
    }
    strip.updateMatrixWorld(true);
    strip.visible = k.card < 0.97;
    // the thread: from the slot to the strip's left end while it lifts, then to the card's figure once it lands
    const slotW = sheetGroup.localToWorld(new THREE.Vector3(home.x - SW * slot.w / 2 + 0.03, home.y, 0.017));
    const tip = k.fly > 0.97 ? domAt(value, 2.0, 0.02) : strip.localToWorld(new THREE.Vector3(stripBase[0] + 0.01, 0, 0.002));
    const mid = slotW.clone().lerp(tip, 0.5); mid.z += 0.6; mid.y += 0.15;
    if (phone && k.fly > 0) { const gx = -frustH * camera.aspect / 2 + frustH * 0.012; mid.x += (gx - mid.x) * k.fly; }
    let curve = new THREE.QuadraticBezierCurve3(slotW, mid, tip);
    // on a phone the card has the full width, so the thread comes up from below to its corner, and lights its edge
    if (phone && k.fly > 0.97) { const a = slotW, b = domAt(card, 2.0, 0.01, 0.99); curve = new THREE.QuadraticBezierCurve3(a, a.clone().lerp(b, 0.5), b); }
    const r = frustH * 0.0016; // about two pixels, at any stage size
    core = tube(core, coreMat, curve, r, k.thread); glow = tube(glow, glowMat, curve, r * 4, k.thread);
    lamp.intensity = 300 * (0.3 + 0.7 * k.lamp); lamp.target.position.copy(sheetGroup.position);
    renderer.render(scene, camera);
    // the rows' pairing, for the page's checks: how far each label's line and its figure's line sit apart on
    // screen, as a share of the row pitch (0 level; 1 would read a label against the next row's figure)
    const v = new THREE.Vector3(), sy = (x, y) => { const uu = x / (SW / 2), vv = -y / (SH / 2), c = Math.max(0, (uu + vv) / 2 - 0.55); v.set(x, y, 0.012 * uu * uu + 0.09 * c * c).applyMatrix4(sheet.matrixWorld).project(camera); return (1 - v.y) / 2 * H; };
    let skew = 0;
    const ys = rows.map((r) => [sy(-SW / 2 + SW * r.a, SH / 2 - SH * r.y), sy(-SW / 2 + SW * r.b, SH / 2 - SH * r.y)]);
    for (let i = 0; i + 1 < ys.length; i++) { const pitch = Math.abs(ys[i + 1][0] - ys[i][0]) || 1; skew = Math.max(skew, Math.abs(ys[i][0] - ys[i][1]) / pitch); }
    hero.dataset.trSkew = skew.toFixed(2);
    // the page's side of the move: the card opens where the thread lands, then its rows and the call;
    // the headline steps back while the sheet has the stage, and the caption goes when the strip flies
    const set = (n, v) => hero.style.setProperty(n, v.toFixed(3));
    // the card opens only as the strip arrives (never a sliver of it standing on the sheet before), its rows after it;
    // the caption is gone before the card's edge reaches it
    const arrive = clamp01((k.fly - 0.55) / 0.45);
    set('--tr-card', Math.min(k.card, arrive)); set('--tr-rows', Math.min(k.rows, clamp01((k.fly - 0.75) / 0.25)));
    const capV = Math.min(k.cap, clamp01(1 - k.fly / 0.4));
    set('--tr-code', k.code); set('--tr-cap', capV); set('--tr-hl', k.hl); set('--tr-lit', clamp01((k.fly - 0.9) * 10));
    cap.style.visibility = capV < 0.01 ? 'hidden' : ''; // gone, it is not a link a tab or a tap can find
    set('--tr-up', phone ? lift() * k.code : 0);
  }

  // a keyboard visitor who tabs into the card or the call before the scroll has opened it is taken there
  const share = (b) => b / (BEATS - 1) * (1 - TAIL); // the progress at which beat b is reached
  const beatTop = (b) => { const r = wrap().getBoundingClientRect(); return scrollY + r.top - (parseFloat(getComputedStyle(pin()).top) || 0) + (r.height - pin().offsetHeight) * share(b) + 2; };
  const onFocus = (e) => {
    const b = code.closest('.same-call').contains(e.target) ? 3 : card.contains(e.target) ? 2 : -1;
    if (b > 0 && progress < share(b - 0.25)) window.scrollTo({ top: beatTop(b), behavior: 'instant' });
  };
  live.addEventListener('focusin', onFocus);
  place();
  await load(o.cik, o.name);
  const ro = new ResizeObserver(() => { place(); render(progress); });
  ro.observe(hero); ro.observe(stage); if (copy) ro.observe(copy);
  const watcher = new IntersectionObserver((es) => {
    visible = es.some((e) => e.isIntersecting);
    if (visible && !running) { running = fresh = true; last = performance.now(); raf = requestAnimationFrame(frame); }
  });
  watcher.observe(hero);
  progress = target(); render(progress);

  return {
    load,
    destroy() {
      watcher.disconnect(); ro.disconnect(); if (raf) cancelAnimationFrame(raf); visible = false;
      live.removeEventListener('focusin', onFocus); cap.replaceChildren(); cap.style.visibility = ''; delete hero.dataset.trValue; delete hero.dataset.trAccession; delete hero.dataset.trTag; delete hero.dataset.trSkew;
      for (const n of ['--tr-card', '--tr-rows', '--tr-code', '--tr-cap', '--tr-hl', '--tr-up', '--tr-lit']) hero.style.removeProperty(n);
      for (const m of [core, glow]) if (m) m.geometry.dispose();
      if (sheet) { sheet.geometry.dispose(); strip.geometry.dispose(); }
      disposables.forEach((d) => d.dispose && d.dispose()); renderer.dispose(); canvas.remove();
    },
  };
}
