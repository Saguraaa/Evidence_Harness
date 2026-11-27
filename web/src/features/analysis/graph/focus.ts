// Pure logic of the evidence graph: neighbor lookup, card text, deterministic seed positions and
// the ring geometry of focus mode. Nothing here touches Cytoscape or the DOM.
import type { S } from '../../../api/client';

type GNode = Omit<S['GraphNode'], 'contract_version'>;
type GEdge = Omit<S['GraphEdge'], 'contract_version'>;
export type GraphLike = { nodes?: GNode[]; edges?: GEdge[] };

export const kindNames: Record<GNode['kind'], string> = {
  Answer: '回答',
  Claim: '论断',
  Excerpt: '证据片段',
  Source: '资料来源',
  Step: '核验步骤',
};
export const edgeNames: Record<string, string> = {
  excerpt_of: '源自',
  supports: '支持',
  refutes: '反驳',
  conditional: '条件支持',
  condition_mismatch: '条件不匹配',
  cites: '引用',
  verified_by: '推断核验',
  similar: '相似待确认',
};
// Neighbors are ordered by the first of these that connects them to the focused node.
const edgeOrder = Object.keys(edgeNames);
const rank = (kind: string) => {
  const i = edgeOrder.indexOf(kind);
  return i < 0 ? edgeOrder.length : i;
};

// Ids one hop away from `id`, in either edge direction, without duplicates or the node itself,
// ordered by edge kind, then label, then id (so the ring is stable between renders).
export function neighbors(g: GraphLike, id: string): string[] {
  const best = new Map<string, number>();
  for (const e of g.edges ?? []) {
    const other = e.source === id ? e.target : e.target === id ? e.source : '';
    if (!other || other === id) continue;
    best.set(other, Math.min(best.get(other) ?? Infinity, rank(e.kind)));
  }
  const label = new Map((g.nodes ?? []).map((n) => [n.id, n.label]));
  return [...best.keys()]
    .filter((n) => label.has(n))
    .sort(
      (a, b) =>
        best.get(a)! - best.get(b)! ||
        label.get(a)!.localeCompare(label.get(b)!) ||
        a.localeCompare(b),
    );
}

export const clip = (s: string, n = 24) => {
  const flat = s.replace(/\s+/g, ' ').trim();
  return flat.length > n ? flat.slice(0, n - 1) + '…' : flat;
};
const stances: Record<string, string> = { support: '支持', counter: '反驳', conditional: '条件' };
const known = (v: unknown) => (v === undefined || v === null || v === '' ? '未知' : String(v));

// Two lines of a focus-mode card.
export function cardText(
  node: GNode,
  // number of evidence items the answer cites (edges of kind `cites`)
  cited = 0,
): [string, string] {
  const d = node.data ?? {};
  switch (node.kind) {
    case 'Source':
      return [clip(node.label), known(d.source_id)];
    case 'Excerpt':
      return [
        `p.${known(d.page)} §${known(d.section)} ${stances[String(d.stance)] ?? '未知'}`,
        d.quote ? clip(String(d.quote)) : '无引文',
      ];
    case 'Claim':
      return [`${known(d.claim_id)} ${clip(node.label)}`, known(d.status)];
    case 'Answer':
      return ['本轮回答', `引用证据 ${cited} 条`];
    case 'Step':
      return [clip(node.label), '推断核验'];
  }
}
export const citedCount = (g: GraphLike, id: string) =>
  (g.edges ?? []).filter((e) => e.source === id && e.kind === 'cites').length;

export const tipText = (node: GNode) => `${kindNames[node.kind]} · ${clip(node.label)}`;

export type Point = { x: number; y: number };

// Top-to-bottom order of the overview: input to output. Steps hang just below the excerpts that
// they verify.
export const rankOrder: GNode['kind'][] = ['Source', 'Excerpt', 'Step', 'Claim', 'Answer'];
const kindRank = (kind: GNode['kind']) => rankOrder.indexOf(kind);

// The edges as the overview layout sees them: each one pointing from the upstream kind to the
// downstream kind, whichever way the data points. `similar` edges and edges between nodes of the
// same kind (condition_mismatch) do not constrain ranks, so they are left out. Only the layout
// uses these; the edges drawn keep their own direction.
export function layoutEdges(g: GraphLike): GEdge[] {
  const kind = new Map((g.nodes ?? []).map((n) => [n.id, n.kind]));
  const seen = new Set<string>();
  const out: GEdge[] = [];
  for (const e of g.edges ?? []) {
    const from = kind.get(e.source);
    const to = kind.get(e.target);
    if (e.kind === 'similar' || !from || !to || from === to) continue;
    const up = kindRank(from) < kindRank(to);
    const edge = up ? e : { ...e, source: e.target, target: e.source };
    const key = `${edge.source}|${edge.target}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(edge);
  }
  return out;
}

// Weight of the guide edges below: strong enough that every node of a kind sits on one row.
export const GUIDE_WEIGHT = 10;
export const guideId = (kind: GNode['kind']) => `rank:${kind}`;
// Input of the layered layout: the oriented edges plus one invisible guide node between each two
// kinds that are present, joined to every node of the kind above and the kind below. Ranks then
// follow `rankOrder` even for nodes that no edge ties together (an Answer only cites excerpts, yet
// belongs below the claims). Guide nodes only exist for the layout; their positions are dropped.
export function layoutPlan(g: GraphLike) {
  const nodes = g.nodes ?? [];
  const present = rankOrder.filter((k) => nodes.some((n) => n.kind === k));
  const edges = layoutEdges(g).map((e) => ({ source: e.source, target: e.target, weight: 1 }));
  const guides: string[] = [];
  present.slice(1).forEach((kind, i) => {
    const above = present[i];
    guides.push(guideId(kind));
    for (const n of nodes) {
      if (n.kind === above)
        edges.push({ source: n.id, target: guideId(kind), weight: GUIDE_WEIGHT });
      if (n.kind === kind)
        edges.push({ source: guideId(kind), target: n.id, weight: GUIDE_WEIGHT });
    }
  });
  return { nodes: nodes.map((n) => n.id), guides, edges };
}

export type Size = { w: number; h: number };
export type Ring = {
  radius: number;
  // card centers relative to the focused node, in the order of the input sizes
  positions: Point[];
  // where each edge label sits (center of the visible part of the edge)
  labels: Point[];
};
export const RING = { gap: 28, label: { w: 72, h: 20 } };

// distance from the center of a w x h box to its border along the direction (dx, dy)
function exit({ w, h }: Size, dx: number, dy: number) {
  const tx = dx === 0 ? Infinity : w / 2 / Math.abs(dx);
  const ty = dy === 0 ? Infinity : h / 2 / Math.abs(dy);
  return Math.min(tx, ty);
}
const overlaps = (a: Point, as: Size, b: Point, bs: Size, margin: number) =>
  Math.abs(a.x - b.x) < (as.w + bs.w) / 2 + margin &&
  Math.abs(a.y - b.y) < (as.h + bs.h) / 2 + margin;

// Ring of cards around a center card at the origin. Every card is bounded by its diagonal circle,
// so neighbors keep `gap` between them and from the center card; the radius is then raised until
// the edge label of every spoke (placed mid-way between the two borders it joins) is clear of all
// cards. Neighbors keep the given order, clockwise from twelve o'clock.
export function focusLayout(
  center: Size,
  items: Size[],
  { gap = RING.gap, label = RING.label } = {},
): Ring {
  const n = items.length;
  const diag = (s: Size) => Math.hypot(s.w, s.h);
  if (!n) return { radius: 0, positions: [], labels: [] };
  const widest = Math.max(...items.map(diag));
  // distance between the centers of neighbors i and i + 1 (cyclic) that keeps them apart
  const need = items.map((s, i) => (diag(s) + diag(items[(i + 1) % n])) / 2 + gap);
  const steps = (r: number) => need.map((d) => 2 * Math.asin(Math.min(1, d / (2 * r))));
  const total = (r: number) => steps(r).reduce((a, b) => a + b, 0);
  let radius = Math.max(
    need.reduce((a, b) => a + b, 0) / (2 * Math.PI),
    diag(center) / 2 + widest / 2 + gap,
  );
  if (n > 1) {
    // the chord of a step is shorter than its arc, so grow until the steps fit in one turn
    let hi = radius;
    while (total(hi) > 2 * Math.PI) hi *= 1.5;
    let lo = radius;
    for (let i = 0; i < 40; i++) {
      const mid = (lo + hi) / 2;
      if (total(mid) > 2 * Math.PI) lo = mid;
      else hi = mid;
    }
    radius = hi;
  }
  const build = (r: number): Ring => {
    const step = n > 1 ? steps(r).map((s) => s + (2 * Math.PI - total(r)) / n) : [];
    const positions: Point[] = [];
    const labels: Point[] = [];
    let angle = -Math.PI / 2;
    items.forEach((size, i) => {
      const dx = Math.cos(angle);
      const dy = Math.sin(angle);
      positions.push({ x: r * dx, y: r * dy });
      const inner = exit(center, dx, dy);
      const outer = exit(size, dx, dy);
      const mid = (inner + r - outer) / 2;
      labels.push({ x: mid * dx, y: mid * dy });
      angle += step[i] ?? 0;
    });
    return { radius: r, positions, labels };
  };
  const clear = (ring: Ring) =>
    ring.labels.every(
      (l) =>
        !overlaps(l, label, { x: 0, y: 0 }, center, 2) &&
        ring.positions.every((p, j) => !overlaps(l, label, p, items[j], 2)),
    );
  let ring = build(radius);
  for (let i = 0; i < 60 && !clear(ring); i++) ring = build((radius *= 1.06));
  return ring;
}

export type Box = { x1: number; y1: number; x2: number; y2: number };
// Zoom and pan that put `box` in the middle of a w x h viewport.
export function fitView(box: Box, view: Size, pad: number, minZoom: number, maxZoom: number) {
  const bw = Math.max(1, box.x2 - box.x1);
  const bh = Math.max(1, box.y2 - box.y1);
  const zoom = Math.min(
    maxZoom,
    Math.max(minZoom, Math.min((view.w - 2 * pad) / bw, (view.h - 2 * pad) / bh)),
  );
  return {
    zoom,
    pan: {
      x: view.w / 2 - (zoom * (box.x1 + box.x2)) / 2,
      y: view.h / 2 - (zoom * (box.y1 + box.y2)) / 2,
    },
  };
}
