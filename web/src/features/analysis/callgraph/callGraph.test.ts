import { describe, expect, it } from 'vitest';
import { model, type Event, type Span } from '../model';
import { callGraph, inputSummary, subtitle } from './callGraph';

const t0 = 1_000_000;
const now = t0 + 20_000;
const span = (
  id: string,
  kind: Span['kind'],
  parent: string | undefined,
  from: number,
  to: number | null,
  extra: Partial<Span> = {},
): Span => ({
  contract_version: '1.0',
  id,
  kind,
  label: id,
  relation: 'observed',
  parent_span_id: parent,
  started_at: t0 + from,
  ended_at: to == null ? undefined : t0 + to,
  status: 'ok',
  data: {},
  ...extra,
});
const events = (spans: Span[]): Event[] =>
  spans.map((s) => ({
    contract_version: '1.0',
    id: `ev_${s.id}`,
    created_at: '2026-11-26T00:00:00.000Z',
    timestamp_ms: s.started_at,
    task_id: 'ws_1',
    conversation_id: 'cv_1',
    run_id: 'run_1',
    source: 'local',
    type: 'run.started',
    relation: 'observed',
    data: { span: s },
  }));
const build = (spans: Span[], collapsed: string[] = []) =>
  callGraph(model(events(spans), new Set(collapsed)).rows, now);
const links = (g: ReturnType<typeof build>) =>
  g.edges.map((e) => `${e.type === 'call' ? 'call' : 'seq'} ${e.source}>${e.target}`);

describe('callGraph', () => {
  // model -> three parallel tools -> model
  const agent = [
    span('run', 'run', undefined, 0, 10_000),
    span('m1', 'model', 'run', 0, 500),
    span('t1', 'tool', 'run', 1000, 5000),
    span('t2', 'tool', 'run', 1500, 4000),
    span('t3', 'tool', 'run', 2000, 6000),
    span('m2', 'model', 'run', 7000, 9000),
  ];
  it('wraps three parallel tools in fork and join junctions between the two model calls', () => {
    const g = build(agent);
    expect(g.nodes.map((n) => n.id)).toEqual([
      'run',
      'm1',
      'fork_t1',
      't1',
      't2',
      't3',
      'join_t1',
      'm2',
    ]);
    expect(g.nodes.filter((n) => n.kind !== 'span').map((n) => [n.kind, n.note])).toEqual([
      ['fork', '并行 ×3'],
      ['join', ''],
    ]);
    expect(links(g)).toEqual([
      'call run>m1',
      'seq m1>fork_t1',
      'seq fork_t1>t1',
      'seq fork_t1>t2',
      'seq fork_t1>t3',
      'seq t1>join_t1',
      'seq t2>join_t1',
      'seq t3>join_t1',
      'seq join_t1>m2',
    ]);
  });
  it('hangs a leading parallel segment off the parent with call edges and no fork', () => {
    const g = build([
      span('run', 'run', undefined, 0, 10_000),
      span('a', 'tool', 'run', 0, 4000),
      span('b', 'tool', 'run', 500, 3000),
      span('m', 'model', 'run', 5000, 6000),
    ]);
    expect(g.nodes.map((n) => n.kind)).toEqual(['span', 'span', 'span', 'join', 'span']);
    expect(g.nodes.find((n) => n.kind === 'join')?.note).toBe('并行 ×2');
    expect(links(g)).toEqual([
      'call run>a',
      'call run>b',
      'seq a>join_a',
      'seq b>join_a',
      'seq join_a>m',
    ]);
  });
  it('chains case steps in order even when their timestamps overlap', () => {
    const g = build([
      span('run', 'run', undefined, 0, 100),
      span('c', 'case', 'run', 0, 100),
      span('s1', 'step', 'c', 10, 40),
      span('s2', 'step', 'c', 20, 50),
      span('s3', 'step', 'c', 30, 60),
      span('s4', 'step', 'c', 40, 70),
    ]);
    expect(g.nodes.every((n) => n.kind === 'span')).toBe(true);
    expect(links(g)).toEqual(['call run>c', 'call c>s1', 'seq s1>s2', 'seq s2>s3', 'seq s3>s4']);
  });
  it('labels each edge with a short summary of the target input', () => {
    const long = { query: 'x'.repeat(80), top_k: 5 };
    const g = build([
      span('run', 'run', undefined, 0, 100),
      span('m', 'model', 'run', 0, 10, { label: 'deepseek-v3' }),
      span('t', 'tool', 'run', 20, 60, { data: { input: long } }),
      span('c', 'case', 't', 20, 60, { data: { scenario: 'paper_applicability' } }),
      span('s', 'step', 'c', 20, 30, {
        label: 'SEARCH_SUPPORT',
        data: { action: 'SEARCH_SUPPORT' },
      }),
      span('w', 'wait', 'run', 70, null),
    ]);
    const label = (target: string) => g.edges.find((e) => e.target === target)?.label;
    expect(label('m')).toBe('deepseek-v3');
    expect(label('t')).toHaveLength(40);
    expect(label('t')).toMatch(/^\{"query":"x+…$/);
    expect(label('c')).toBe('paper_applicability');
    expect(label('s')).toBe('检索支持证据');
    expect(label('w')).toBe('');
    expect(
      inputSummary(span('t', 'tool', undefined, 0, 1, { data: { input: 'plain text' } })),
    ).toBe('plain text');
  });
  it('gives span nodes a short subtitle and junctions none', () => {
    const g = build([
      span('run', 'run', undefined, 0, 100),
      span('m', 'model', 'run', 0, 10, { label: 'deepseek-v3' }),
      span('t', 'tool', 'run', 20, 60, { data: { input: { top_k: 5, path: 'notes/summary.md' } } }),
      span('c', 'case', 't', 20, 60, { data: { scenario: 'paper_applicability_long' } }),
      span('s', 'step', 'c', 20, 30, {
        label: 'SEARCH_SUPPORT',
        data: { action: 'SEARCH_SUPPORT' },
      }),
    ]);
    const short = (id: string) => g.nodes.find((n) => n.id === id)?.short;
    expect(short('run')).toBe('');
    expect(short('m')).toBe('deepseek-v3');
    expect(short('t')).toBe('notes/summary.md');
    expect(short('c')).toBe('paper_applicabi…');
    expect(short('s')).toBe('');
  });
  it('picks the subtitle argument by key preference, then first string, capped at 16 chars', () => {
    const tool = (input: unknown) => subtitle(span('t', 'tool', 'run', 0, 1, { data: { input } }));
    expect(tool({ path: 'a.md', question: 'why?', query: 'q' })).toBe('why?');
    expect(tool({ limit: 3, path: 'a.md', case_id: 'ER-1' })).toBe('a.md');
    expect(tool({ evidence_id: 'E-001', note: 'n' })).toBe('E-001');
    expect(tool({ k: 5, flag: true, name: 'first string', other: 'second' })).toBe('first string');
    expect(tool({ query: 'x'.repeat(30) })).toBe('x'.repeat(15) + '…');
    expect(tool({ k: 5 })).toBe('');
    expect(tool(undefined)).toBe('');
    expect(tool('plain')).toBe('plain');
  });
  it('hides the descendants of a collapsed node but keeps the node', () => {
    const spans = [
      span('run', 'run', undefined, 0, 100),
      span('c', 'case', 'run', 0, 100),
      span('s1', 'step', 'c', 10, 40),
      span('s2', 'step', 'c', 40, 50),
      span('after', 'model', 'run', 110, 120),
    ];
    const open = build(spans);
    expect(open.nodes.find((n) => n.id === 'c')).toMatchObject({
      expandable: true,
      collapsed: false,
    });
    const g = build(spans, ['c']);
    expect(g.nodes.map((n) => n.id)).toEqual(['run', 'c', 'after']);
    expect(g.nodes.find((n) => n.id === 'c')).toMatchObject({ expandable: true, collapsed: true });
    expect(links(g)).toEqual(['call run>c', 'seq c>after']);
  });
  it('flags edges whose target relation is inferred', () => {
    const g = build([
      span('run', 'run', undefined, 0, 100),
      span('a', 'tool', 'run', 0, 10),
      span('b', 'tool', 'run', 20, 30, { relation: 'inferred' }),
      span('c', 'case', 'b', 20, 30, { relation: 'inferred' }),
    ]);
    expect(g.edges.map((e) => [e.target, e.inferred])).toEqual([
      ['a', false],
      ['b', true],
      ['c', true],
    ]);
    expect(g.nodes.map((n) => n.inferred)).toEqual([false, false, true, true]);
  });
});
