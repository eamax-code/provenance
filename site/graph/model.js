/* The knowledge graph's model (G-2, G-3), shared by /graph/ and the company page's Connections: the kinds and
   their shapes, the families of relations, each node's family around a centre, and what is drawn (the centre, one
   hub per family, the open family's members). Pure: no page state, no requests, no drawing. */
// the kinds, each with its shape (drawn the same way in both renderers, the legend and the filters) and its tint
export const KINDS = {
  company: { name: 'Company', shape: 'cube', tint: '--cat-5' },
  person: { name: 'Person', shape: 'sphere', tint: '--cat-1' },
  fund: { name: 'Fund', shape: 'octahedron', tint: '--cat-2' },
  security: { name: 'Security', shape: 'coin', tint: '--cat-8' },
  venue: { name: 'Venue', shape: 'tri', tint: '--cat-3' }, // a trading venue by its MIC (G-1f, 17 Dec)
  place: { name: 'Place', shape: 'pin', tint: '--slate' },
  nonprofit: { name: 'Nonprofit', shape: 'ring', tint: '--cat-4' },
  org: { name: 'Other organisation', shape: 'hexagon', tint: '--stone' }
};
// each relation's family: the rings around the centre, and each family's line style (never colour alone)
export const FAMILY = {
  officer_of: 'gov', director_of: 'gov', ten_pct_owner_of: 'gov', holds: 'hold', fund_holds: 'hold', activist_stake: 'hold',
  subsidiary_of: 'sub', issues: 'sec', listed_on: 'sec', same_ein: 'rel', located_in: 'place', operates_in: 'place'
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
  hexagon: 'M-8 0L-4-7H4L8 0L4 7H-4Z', tri: 'M0-9L8.5 6.5H-8.5Z'
};

// each family's members in their order: holders by the value as filed on their tie to the centre, people by role
// (the chief executive, officers, directors, 10% owners), the rest by name. A filed figure or a role, never a score.
export function families(v, center) {
  const rg = rings(v.nodes, v.edges, center), val = {}, role = {}, fam = {};
  for (const e of v.edges) if (e.source === center || e.target === center) {
    const o = e.source === center ? e.target : e.source, t = (e.attrs || {}).title || '';
    val[o] = Math.max(val[o] || 0, (e.attrs || {}).value_usd || 0);
    role[o] = Math.min(role[o] == null ? 9 : role[o], /chief executive|\bceo\b/i.test(t) ? 0 : e.kind === 'officer_of' ? 1 : e.kind === 'director_of' ? 2 : 3);
  }
  for (const n of v.nodes) { const r = (rg[n.id] || {}).ring; if (r && n.id !== center) (fam[r] = fam[r] || []).push(n); }
  const by = { hold: (a, b) => (val[b.id] || 0) - (val[a.id] || 0), gov: (a, b) => role[a.id] - role[b.id] };
  for (const [f, list] of Object.entries(fam)) list.sort((a, b) => (by[f] ? by[f](a, b) : 0) || a.label.localeCompare(b.label));
  return { rg, fam };
}
// what is drawn: the centre and one hub per family; the open family's members (its first cap until the reader asks
// for all); a route, the selection, and two steps out only from a member that was expanded or is selected. Without
// fans (a phone), families only. o: { center, open, full: Set, fans, sel, route, expanded: Set, cap }
export function scene(v, o) {
  const { rg, fam } = families(v, o.center), show = new Set([o.center]), order = {}, totals = {}, open = o.open && fam[o.open] ? o.open : null, cap = o.cap || 20;
  for (const [f, list] of Object.entries(fam)) {
    list.forEach((n, i) => { order[n.id] = i; });
    const k = f === open && o.fans ? (o.full && o.full.has(f) ? list.length : Math.min(cap, list.length)) : 0;
    list.slice(0, k).forEach((n) => show.add(n.id)); totals[f] = { shown: k, total: list.length };
  }
  for (const id of o.route ? o.route.nodes : []) show.add(id);
  if (o.sel && o.fans) show.add(o.sel);
  for (const n of v.nodes) { const p = (rg[n.id] || {}).parent; if (p && show.has(p) && ((o.expanded && o.expanded.has(p)) || p === o.sel)) show.add(n.id); }
  const nodes = v.nodes.filter((n) => show.has(n.id)), aggs = Object.keys(RINGS).filter((f) => fam[f]).map((f) => { const c = {}; for (const n of fam[f]) c[n.kind] = (c[n.kind] || 0) + 1; return { id: 'fam:' + f, fam: f, label: RINGS[f].name, count: fam[f].length, marks: fam[f].slice(0, 12).map((n) => n.kind), kind: Object.keys(c).sort((a, b) => c[b] - c[a])[0] }; });
  const top = open && o.fans ? fam[open].slice(0, 8).map((n) => n.id) : [];
  return { nodes, edges: v.edges.filter((e) => show.has(e.source) && show.has(e.target)), aggs, rg, order, top, totals, fam, open };
}
