/* The knowledge graph's layout (G-2), off the main thread, our own code. Flat and calm: the centre in the middle, each
   family of relations (board and officers, holders, subsidiaries, securities and listings, same EIN, place) in its
   own sector around it, so the members of two families never interleave. By default a family is one node, its hub,
   at the middle of an equal sector. Opening a family keeps every hub where it was: the folded families narrow to a
   wedge round their hubs and the open one takes the room between its neighbours. Its hub becomes the sector's
   header, on the sector's inner edge, and its members lie on arcs across the sector, the first ones (holders by value
   as filed, people by role) on the outer arc, clockwise. Two steps out, a node fans out beyond the member it hangs
   off. The layout is a pure function of what is shown, so the same graph always lands the same way. */
const NEST = ['gov', 'hold', 'sub', 'sec', 'rel', 'place'];
const HUB = 9, ROW0 = 16, ROW = 3.6, GAP = 0.1, STEP = 3.4, WEDGE = 0.24, CLEAR = 0.7, PAD = 0.04, TAU = Math.PI * 2;
self.onmessage = (m) => {
  const { nodes, center, open } = m.data, pos = {}, sectors = {};
  pos[center] = [0, 0, 0];
  const fams = NEST.filter((f) => nodes.some((n) => n.agg && n.fam === f)), w = (TAU - GAP * fams.length) / (fams.length || 1);
  // equal sectors, the first centred at the top; a hub always at its sector's middle
  fams.forEach((f, i) => { const a0 = -Math.PI / 2 - w / 2 + i * (w + GAP); sectors[f] = { a0, a1: a0 + w, mid: a0 + w / 2 }; });
  const xy = (ang, r) => [Math.cos(ang) * r, 0, Math.sin(ang) * r];
  const k = fams.indexOf(open);
  if (k >= 0) {
    const s = sectors[open];
    if (fams.length > 1) {
      // the folded families narrow to a wedge round their hubs; the open one runs from one neighbour's wedge to the next
      for (const f of fams) if (f !== open) { const t = sectors[f], h = Math.min(WEDGE, w / 2); t.a0 = t.mid - h; t.a1 = t.mid + h; }
      // the open arc keeps clear of its neighbours' hubs and names: it stops CLEAR short of their rays
      const prev = sectors[fams[(k + fams.length - 1) % fams.length]], next = sectors[fams[(k + 1) % fams.length]];
      let a0 = Math.max(prev.a1 + GAP, prev.mid + CLEAR), a1 = Math.min(next.a0 - GAP, next.mid - CLEAR);
      while (a0 > s.mid) a0 -= TAU; while (a1 < s.mid) a1 += TAU;
      if (a1 - a0 > TAU - GAP) a1 = a0 + TAU - GAP;
      s.a0 = a0; s.a1 = a1;
    }
  }
  // a folded family's hub at its sector's middle; ties to the centre bend through it, or, for the open one, through
  // the sector's middle near the centre
  for (const f of fams) sectors[f].bend = xy(sectors[f].mid, f === open ? ROW0 - 4.5 : HUB);
  for (const n of nodes) if (n.agg && n.fam !== open) pos[n.id] = xy(sectors[n.fam].mid, HUB);
  // the open family's members on arcs across its sector: as few arcs as hold them all, filled from the outer one
  const members = nodes.filter((n) => !n.agg && n.fam && n.id !== center).sort((x, y) => x.order - y.order);
  const byFam = {}; for (const n of members) (byFam[n.fam] = byFam[n.fam] || []).push(n);
  // the open family's hub is its arc's header: the first place on the outer arc, before its first member
  if (open && sectors[open]) { const h = nodes.find((n) => n.agg && n.fam === open); if (h) (byFam[open] = byFam[open] || []).unshift(h); }
  for (const [f, list] of Object.entries(byFam)) {
    const s = sectors[f]; if (!s) continue;
    const span = s.a1 - s.a0 - 2 * PAD, cap = (r) => Math.max(1, Math.floor(span * r / STEP) + 1);
    let rows = 1; for (let got = cap(ROW0); got < list.length; rows++) got += cap(ROW0 + rows * ROW);
    let i = 0;
    for (let row = rows - 1; row >= 0 && i < list.length; row--) {
      const r = ROW0 + row * ROW, n = row === 0 ? list.length - i : Math.min(cap(r), list.length - i);
      for (let j = 0; j < n; j++) pos[list[i + j].id] = xy(n === 1 ? s.mid : s.a0 + PAD + span * (j + 0.5) / n, r);
      i += n;
    }
    s.r = ROW0 + (rows - 1) * ROW;
  }
  // two steps out: beyond the member it hangs off, in a small fan
  const kids = {}; for (const n of nodes) if (n.parent && !pos[n.id]) (kids[n.parent] = kids[n.parent] || []).push(n);
  for (const [p, list] of Object.entries(kids)) {
    const pp = pos[p]; if (!pp) continue;
    const ang = Math.atan2(pp[2], pp[0]), r = Math.hypot(pp[0], pp[2]) + 6, spread = Math.min(0.9, list.length * 0.09);
    list.sort((x, y) => x.label.localeCompare(y.label)).forEach((n, j) => { pos[n.id] = xy(ang + (list.length === 1 ? 0 : -spread / 2 + spread * j / (list.length - 1)), r + (j % 2) * 2.2); });
  }
  for (const n of nodes) if (!pos[n.id]) pos[n.id] = xy(Math.PI / 2, ROW0); // nothing is left at the origin
  postMessage({ pos, sectors, done: true });
};
