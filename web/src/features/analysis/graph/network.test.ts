import { describe, expect, it } from 'vitest';
import { layered } from './network';
import { rankOrder } from './focus';

const node = (id: string, kind: (typeof rankOrder)[number]) => ({ id, kind, label: id });
const edge = (source: string, target: string, kind: string) => ({ source, target, kind });
// excerpts point up to their source (excerpt_of) and the answer points up at the excerpts (cites)
const graph = {
  nodes: [
    node('a', 'Answer'),
    node('c1', 'Claim'),
    node('c2', 'Claim'),
    node('e1', 'Excerpt'),
    node('e2', 'Excerpt'),
    node('e3', 'Excerpt'),
    node('s1', 'Source'),
    node('s2', 'Source'),
    node('st', 'Step'),
  ],
  edges: [
    edge('e1', 's1', 'excerpt_of'),
    edge('e2', 's1', 'excerpt_of'),
    edge('e3', 's2', 'excerpt_of'),
    edge('e1', 'c1', 'supports'),
    edge('e2', 'c1', 'refutes'),
    edge('e3', 'c2', 'conditional'),
    edge('e1', 'e2', 'condition_mismatch'),
    edge('c1', 'c2', 'similar'),
    edge('a', 'e1', 'cites'),
    edge('a', 'e3', 'cites'),
    edge('e1', 'st', 'verified_by'),
  ],
};

describe('layered overview layout', () => {
  const at = layered(graph);
  const row = (kind: string) =>
    graph.nodes.filter((n) => n.kind === kind).map((n) => at.get(n.id)!.y);
  it('flows top to bottom: Source, Excerpt, Step, Claim, Answer', () => {
    for (let i = 1; i < rankOrder.length; i++)
      expect(Math.max(...row(rankOrder[i - 1]))).toBeLessThan(Math.min(...row(rankOrder[i])));
  });
  it('puts every node of a kind on one row', () => {
    for (const kind of rankOrder) expect(new Set(row(kind)).size).toBe(1);
  });
  it('gives each node its own spot and leaves out the guide nodes', () => {
    expect(at.size).toBe(graph.nodes.length);
    expect(new Set([...at.values()].map((p) => `${p.x},${p.y}`)).size).toBe(graph.nodes.length);
  });
  it('is the same every time', () => {
    expect([...layered(graph)]).toEqual([...at]);
  });
  it('lays out a graph without edges, or with one kind only', () => {
    expect(layered({ nodes: [node('x', 'Claim'), node('y', 'Claim')], edges: [] }).size).toBe(2);
  });
});
