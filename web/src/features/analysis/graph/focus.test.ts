import { describe, expect, it } from 'vitest';
import {
  cardText,
  citedCount,
  clip,
  fitView,
  focusLayout,
  layoutEdges,
  layoutPlan,
  neighbors,
  rankOrder,
  RING,
  type Size,
} from './focus';

const node = (id: string, kind: string, label = id, data: Record<string, unknown> = {}) =>
  ({ id, kind, label, data }) as Parameters<typeof cardText>[0];
const edge = (source: string, target: string, kind: string) => ({ source, target, kind });

describe('neighbors', () => {
  const g = {
    nodes: [
      node('a', 'Excerpt'),
      node('b', 'Claim', 'beta'),
      node('c', 'Source', 'alpha'),
      node('d', 'Answer'),
      node('e', 'Claim'),
    ],
    edges: [
      edge('a', 'b', 'supports'),
      edge('c', 'a', 'excerpt_of'),
      edge('a', 'b', 'refutes'),
      edge('b', 'a', 'similar'),
      edge('d', 'a', 'cites'),
      edge('a', 'a', 'similar'),
      edge('b', 'e', 'supports'),
    ],
  };
  it('takes both edge directions, once each, without the node itself or 2-hop nodes', () => {
    const ids = neighbors(g, 'a');
    expect(ids).toHaveLength(3);
    expect(new Set(ids)).toEqual(new Set(['b', 'c', 'd']));
    expect(neighbors(g, 'e')).toEqual(['b']);
  });
  it('orders by edge kind, then label', () => {
    expect(neighbors(g, 'a')).toEqual(['c', 'b', 'd']);
    const tie = {
      nodes: [node('x', 'Claim'), node('p', 'Claim', 'zeta'), node('q', 'Claim', 'alpha')],
      edges: [edge('x', 'p', 'supports'), edge('q', 'x', 'supports')],
    };
    expect(neighbors(tie, 'x')).toEqual(['q', 'p']);
  });
  it('ignores edges to nodes that are not in the graph', () => {
    expect(
      neighbors({ nodes: [node('a', 'Claim')], edges: [edge('a', 'ghost', 'cites')] }, 'a'),
    ).toEqual([]);
  });
});

describe('card text', () => {
  it('shortens long titles and quotes to 24 characters', () => {
    const long = 'x'.repeat(40);
    expect(clip(long)).toHaveLength(24);
    expect(clip(long).endsWith('…')).toBe(true);
    expect(clip('短标题')).toBe('短标题');
    expect(cardText(node('s', 'Source', long, { source_id: 'kb-1' }))).toEqual([
      clip(long),
      'kb-1',
    ]);
  });
  it('builds the excerpt card from page, section, stance and quote', () => {
    const [top, bottom] = cardText(
      node('e', 'Excerpt', 't', {
        page: 12,
        section: '3.1',
        stance: 'counter',
        quote: `  ${'q'.repeat(30)}\n`,
      }),
    );
    expect(top).toBe('p.12 §3.1 反驳');
    expect(bottom).toBe(clip('q'.repeat(30)));
  });
  it('says 未知 for a missing page, section or stance', () => {
    expect(cardText(node('e', 'Excerpt', 't', { quote: 'q' }))).toEqual(['p.未知 §未知 未知', 'q']);
    expect(cardText(node('e', 'Excerpt', 't', { page: null, section: '', stance: 'odd' }))[0]).toBe(
      'p.未知 §未知 未知',
    );
    expect(cardText(node('e', 'Excerpt', 't', { stance: 'support' }))[0]).toBe('p.未知 §未知 支持');
    expect(cardText(node('e', 'Excerpt', 't', { stance: 'conditional' }))[0]).toContain('条件');
  });
  it('builds claim, answer and step cards', () => {
    expect(
      cardText(node('c', 'Claim', 'c'.repeat(30), { claim_id: 'C1', status: 'supported' })),
    ).toEqual([`C1 ${clip('c'.repeat(30))}`, 'supported']);
    expect(cardText(node('c', 'Claim', 'text'))).toEqual(['未知 text', '未知']);
    expect(cardText(node('a', 'Answer', '本轮回答'), 3)).toEqual(['本轮回答', '引用证据 3 条']);
    expect(cardText(node('s', 'Step', '证据核验'))).toEqual(['证据核验', '推断核验']);
  });
  it('counts the evidence an answer cites', () => {
    const g = {
      edges: [edge('a', 'x', 'cites'), edge('a', 'y', 'cites'), edge('b', 'a', 'cites')],
    };
    expect(citedCount(g, 'a')).toBe(2);
  });
});

describe('layout edges', () => {
  const g = {
    nodes: [
      node('s', 'Source'),
      node('e1', 'Excerpt'),
      node('e2', 'Excerpt'),
      node('st', 'Step'),
      node('c1', 'Claim'),
      node('c2', 'Claim'),
      node('a', 'Answer'),
    ],
    edges: [
      edge('e1', 's', 'excerpt_of'),
      edge('e1', 'c1', 'supports'),
      edge('c1', 'e2', 'refutes'),
      edge('a', 'e1', 'cites'),
      edge('e1', 'st', 'verified_by'),
      edge('c1', 'c2', 'similar'),
      edge('e1', 'e2', 'condition_mismatch'),
      edge('s', 'e1', 'excerpt_of'),
      edge('e1', 'ghost', 'cites'),
    ],
  };
  const pairs = layoutEdges(g).map((e) => `${e.source}>${e.target}`);
  it('points every edge from the upstream kind to the downstream kind', () => {
    expect(pairs).toEqual(['s>e1', 'e1>c1', 'e2>c1', 'e1>a', 'e1>st']);
  });
  it('drops similar edges, same-kind edges, unknown nodes and reversed duplicates', () => {
    expect(pairs).not.toContain('c1>c2');
    expect(pairs.filter((p) => p === 's>e1')).toHaveLength(1);
    expect(pairs.some((p) => p.includes('ghost') || p.includes('e1>e2'))).toBe(false);
  });
  it('does not change the edges it is given', () => {
    expect(g.edges[0]).toEqual(edge('e1', 's', 'excerpt_of'));
  });
  it('ranks Step just below Excerpt and Answer last', () => {
    expect(rankOrder).toEqual(['Source', 'Excerpt', 'Step', 'Claim', 'Answer']);
  });
  it('adds one guide node between each two kinds present, joined to both neighbors', () => {
    const plan = layoutPlan({ nodes: g.nodes.filter((n) => n.kind !== 'Step'), edges: g.edges });
    expect(plan.guides).toEqual(['rank:Excerpt', 'rank:Claim', 'rank:Answer']);
    const into = (id: string) => plan.edges.filter((e) => e.target === id).map((e) => e.source);
    const from = (id: string) => plan.edges.filter((e) => e.source === id).map((e) => e.target);
    expect(into('rank:Claim')).toEqual(['e1', 'e2']);
    expect(from('rank:Claim')).toEqual(['c1', 'c2']);
    expect(into('rank:Answer')).toEqual(['c1', 'c2']);
    expect(from('rank:Answer')).toEqual(['a']);
    expect(plan.nodes).not.toContain('rank:Claim');
  });
});

type Placed = { x: number; y: number } & Size;
const rects = (center: Size, items: Size[], at: { x: number; y: number }[]): Placed[] => [
  { x: 0, y: 0, ...center },
  ...items.map((s, i) => ({ ...at[i], ...s })),
];
const apart = (a: Placed, b: Placed, margin = 0) =>
  Math.abs(a.x - b.x) >= (a.w + b.w) / 2 + margin ||
  Math.abs(a.y - b.y) >= (a.h + b.h) / 2 + margin;
// deterministic mix of card sizes between the call graph's minimum and a two-line card
const mixed = (n: number): Size[] =>
  Array.from({ length: n }, (_, i) => ({ w: 96 + ((i * 53) % 190), h: 36 + ((i * 17) % 40) }));

describe('focus layout', () => {
  const center = { w: 210, h: 56 };
  for (const n of [1, 3, 20]) {
    it(`keeps ${n} mixed-size neighbor card(s) and the center card apart`, () => {
      const items = mixed(n);
      const ring = focusLayout(center, items);
      expect(ring.positions).toHaveLength(n);
      const all = rects(center, items, ring.positions);
      for (let i = 0; i < all.length; i++)
        for (let j = i + 1; j < all.length; j++)
          expect(apart(all[i], all[j]), `${i} vs ${j}`).toBe(true);
    });
    it(`leaves the edge label of each of ${n} spoke(s) clear of every card`, () => {
      const items = mixed(n);
      const ring = focusLayout(center, items);
      const all = rects(center, items, ring.positions);
      for (const l of ring.labels) {
        const box = { ...l, ...RING.label };
        for (const card of all) expect(apart(box, card, 1)).toBe(true);
      }
    });
  }
  it('lies on a circle around the center card, which stays at the origin', () => {
    const ring = focusLayout(center, mixed(7));
    for (const p of ring.positions) expect(Math.hypot(p.x, p.y)).toBeCloseTo(ring.radius, 6);
    expect(ring.radius).toBeGreaterThan(Math.hypot(center.w, center.h) / 2);
  });
  it('is deterministic and keeps the order of the neighbors, clockwise from the top', () => {
    const items = mixed(5);
    expect(focusLayout(center, items)).toEqual(focusLayout(center, items));
    const [first, second] = focusLayout(center, items).positions;
    expect(first.x).toBeCloseTo(0, 6);
    expect(first.y).toBeLessThan(0);
    expect(second.x).toBeGreaterThan(0);
  });
  it('grows with the number of neighbors and has nothing to place for none', () => {
    expect(focusLayout(center, [])).toEqual({ radius: 0, positions: [], labels: [] });
    expect(focusLayout(center, mixed(20)).radius).toBeGreaterThan(
      focusLayout(center, mixed(3)).radius,
    );
  });
});

describe('fit view', () => {
  it('centers the box in the viewport and respects the zoom limits', () => {
    const view = fitView({ x1: 0, y1: 0, x2: 100, y2: 50 }, { w: 400, h: 200 }, 0, 0.15, 1.5);
    expect(view.zoom).toBe(1.5);
    expect(view.pan).toEqual({ x: 200 - 75, y: 100 - 37.5 });
    const wide = fitView({ x1: 0, y1: 0, x2: 4000, y2: 10 }, { w: 400, h: 200 }, 20, 0.15, 1.5);
    expect(wide.zoom).toBe(0.15);
  });
});
