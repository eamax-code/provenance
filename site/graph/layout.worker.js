/* The knowledge graph's layout (G-2), off the main thread, our own code. One step out from the centre, each node
   sits on its family's ring (board and officers, holders, subsidiaries, securities and listings, same EIN), evenly
   spaced and pinned, so the shape itself says who governs, who owns and what it owns; places lie on the floor below.
   Two steps out, a node hangs off the ring node it connects to and settles by a small force layout (repulsion,
   springs, a pull outward from its parent). Ring sizes follow their counts. A node keeps its slot while its ring
   keeps it, so a new date or an expansion re-forms the graph instead of scattering it. With still:true (reduced
   motion) it runs to rest and posts once. */
// each ring's height, and the order rings nest in from the centre; a ring's radius follows its count
const RING = { gov: { y: 4.5 }, hold: { y: 1.5 }, sub: { y: -1.5 }, sec: { y: -4 }, rel: { y: -2.5 } }, NEST = ['gov', 'hold', 'sub', 'sec', 'rel'];
const FLOOR = -11, PHASE = { gov: 0.2, hold: 0.9, sub: 0.45, sec: 1.4, rel: 2.1 };
let run = 0;
self.onmessage = (m) => {
  const { nodes, edges, seed, center, still } = m.data, my = ++run;
  const pos = {}, rings = {};
  // the rings: members in a stable order (kind, then label), evenly round the circle; a full ring grows
  const members = {};
  for (const n of nodes) if (n.ring && n.ring !== 'place' && n.id !== center) (members[n.ring] = members[n.ring] || []).push(n);
  let inner = 5;
  for (const f of NEST) {
    const list = members[f]; if (!list) continue;
    list.sort((a, b) => a.kind.localeCompare(b.kind) || a.label.localeCompare(b.label));
    const base = RING[f], r = Math.max(inner + 4, list.length * 2.2 / (2 * Math.PI)); inner = r;
    rings[f] = { r, y: base.y, count: list.length };
    list.forEach((n, i) => { const a = PHASE[f] + i / list.length * Math.PI * 2; pos[n.id] = [Math.cos(a) * r, base.y, Math.sin(a) * r]; });
  }
  const places = nodes.filter((n) => n.ring === 'place');
  places.forEach((n, i) => { const a = i / Math.max(1, places.length) * Math.PI * 2; const r = places.length > 1 ? 5 : 0; pos[n.id] = [Math.cos(a) * r, FLOOR, Math.sin(a) * r]; });
  if (places.length) rings.place = { r: 0, y: FLOOR, count: places.length };
  pos[center] = [0, 0, 0];
  // two steps out: start beyond the parent, away from the centre, then settle
  const free = nodes.filter((n) => !pos[n.id]);
  const idx = new Map(free.map((n, i) => [n.id, i])), N = free.length;
  const P = new Float64Array(N * 3), V = new Float64Array(N * 3);
  let s = 7919; const rnd = () => ((s = (s * 16807) % 2147483647) / 2147483647) - 0.5;
  free.forEach((n, i) => {
    const p = pos[n.parent] || [0, 0, 0], k = Math.hypot(p[0], p[2]) || 1, out = seed[n.id];
    if (out) { P.set(out, i * 3); return; }
    P[i * 3] = p[0] + p[0] / k * 6 + rnd() * 3; P[i * 3 + 1] = p[1] + rnd() * 3; P[i * 3 + 2] = p[2] + p[2] / k * 6 + rnd() * 3;
  });
  const links = edges.map(([a, b]) => [a, b]).filter(([a, b]) => idx.has(a) || idx.has(b));
  const at = (id) => idx.has(id) ? [P[idx.get(id) * 3], P[idx.get(id) * 3 + 1], P[idx.get(id) * 3 + 2]] : pos[id] || [0, 0, 0];
  const done = () => { free.forEach((n, i) => { pos[n.id] = [P[i * 3], P[i * 3 + 1], P[i * 3 + 2]]; }); return { pos, rings }; };
  const ticks = N ? 260 : 0; let t = 0;
  const step = () => {
    if (my !== run) return;
    const alpha = 1 - t / Math.max(1, ticks);
    for (let i = 0; i < N; i++) for (let j = i + 1; j < N; j++) {
      let dx = P[i * 3] - P[j * 3], dy = P[i * 3 + 1] - P[j * 3 + 1], dz = P[i * 3 + 2] - P[j * 3 + 2]; const d2 = dx * dx + dy * dy + dz * dz + 0.01, f = 14 / d2 * alpha, d = Math.sqrt(d2);
      dx *= f / d; dy *= f / d; dz *= f / d; V[i * 3] += dx; V[i * 3 + 1] += dy; V[i * 3 + 2] += dz; V[j * 3] -= dx; V[j * 3 + 1] -= dy; V[j * 3 + 2] -= dz;
    }
    for (const [a, b] of links) {
      const pa = at(a), pb = at(b), dx = pb[0] - pa[0], dy = pb[1] - pa[1], dz = pb[2] - pa[2], d = Math.hypot(dx, dy, dz) + 0.01, f = (d - 5) / d * 0.05 * alpha;
      if (idx.has(a)) { const i = idx.get(a) * 3; V[i] += dx * f; V[i + 1] += dy * f; V[i + 2] += dz * f; }
      if (idx.has(b)) { const i = idx.get(b) * 3; V[i] -= dx * f; V[i + 1] -= dy * f; V[i + 2] -= dz * f; }
    }
    for (let i = 0; i < N; i++) for (let k = 0; k < 3; k++) { V[i * 3 + k] *= 0.6; P[i * 3 + k] += V[i * 3 + k]; }
    t++;
    if (!still && t % 10 === 0) postMessage(Object.assign(done(), { done: false }));
    if (t < ticks) { if (still) step(); else setTimeout(step, 0); } else postMessage(Object.assign(done(), { done: true }));
  };
  if (ticks) step(); else postMessage(Object.assign(done(), { done: true }));
};
