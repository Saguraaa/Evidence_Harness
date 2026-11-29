import { describe, expect, it, vi } from 'vitest';
import {
  concurrency,
  displayRows,
  groupLabel,
  groupRanges,
  model,
  parallelGroups,
  spanName,
  type Event,
  type Span,
} from '../model';

const t0 = 1_000_000;
const span = (
  id: string,
  kind: Span['kind'],
  parent: string | undefined,
  from: number,
  to: number | null,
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
const ids = (rows: { span: Span }[]) => rows.map((r) => r.span.id);

// Agent01 run with three tools overlapping in time; the first tool runs a case with two steps.
const parallel = [
  span('run', 'run', undefined, 0, 10_000),
  span('t1', 'tool', 'run', 1000, 5000),
  span('t2', 'tool', 'run', 1500, 4000),
  span('t3', 'tool', 'run', 2000, 6000),
  span('c1', 'case', 't1', 1000, 5000),
  span('s1', 'step', 'c1', 1000, 2000),
  span('s2', 'step', 'c1', 2000, 3000),
];

describe('call tree model', () => {
  it('sorts children by start time, ties by id, and keeps collapsed rows without descendants', () => {
    const spans = [
      span('run', 'run', undefined, 0, 100),
      span('b', 'tool', 'run', 20, 30),
      span('c', 'tool', 'run', 10, 30),
      span('a', 'tool', 'run', 20, 30),
      span('c-child', 'step', 'c', 11, 12),
    ];
    expect(ids(model(events(spans)).rows)).toEqual(['run', 'c', 'c-child', 'a', 'b']);
    const folded = model(events(spans), new Set(['c'])).rows;
    expect(ids(folded)).toEqual(['run', 'c', 'a', 'b']);
    expect(folded.find((r) => r.span.id === 'c')).toMatchObject({ hasChildren: true });
  });
  it('derives depth, isLast and guides for a three-level tree', () => {
    const rows = model(
      events([
        span('run', 'run', undefined, 0, 100),
        span('a', 'tool', 'run', 10, 50),
        span('a1', 'case', 'a', 11, 20),
        span('x', 'step', 'a1', 12, 13),
        span('a2', 'case', 'a', 21, 30),
        span('b', 'tool', 'run', 60, 70),
      ]),
    ).rows;
    expect(rows.map((r) => [r.span.id, r.depth, r.hasChildren, r.isLast, r.guides])).toEqual([
      ['run', 0, true, true, []],
      ['a', 1, true, false, []],
      ['a1', 2, true, false, [true]],
      ['x', 3, false, true, [true, true]],
      ['a2', 2, false, true, [true]],
      ['b', 1, false, true, []],
    ]);
  });
});

describe('parallel groups', () => {
  const now = t0 + 20_000;
  const rows = () => model(events(parallel)).rows;
  it('groups three overlapping siblings with their span and overlap time', () => {
    const groups = parallelGroups(rows(), now);
    expect(groups).toHaveLength(1);
    expect(groups[0]).toMatchObject({
      parentId: 'run',
      memberIds: ['t1', 't2', 't3'],
      start: t0 + 1000,
      end: t0 + 6000,
      overlap: 3500,
      from: t0 + 1500,
      to: t0 + 5000,
    });
    expect(groupLabel(groups[0])).toBe('并行 ×3 · 重叠 3.50s');
  });
  it('does not group siblings that only run one after another', () => {
    const sequential = model(
      events([
        span('run', 'run', undefined, 0, 100),
        span('a', 'tool', 'run', 0, 10),
        span('b', 'tool', 'run', 10, 20),
        span('c', 'tool', 'run', 30, 40),
      ]),
    ).rows;
    expect(parallelGroups(sequential, t0 + 100)).toEqual([]);
  });
  it('chains transitive overlaps and keeps a separate sibling out', () => {
    const chain = model(
      events([
        span('run', 'run', undefined, 0, 100),
        span('a', 'tool', 'run', 0, 10),
        span('b', 'tool', 'run', 5, 15),
        span('c', 'tool', 'run', 12, 20),
        span('d', 'tool', 'run', 50, 60),
      ]),
    ).rows;
    const [group, ...rest] = parallelGroups(chain, t0 + 100);
    expect(rest).toEqual([]);
    expect(group).toMatchObject({
      memberIds: ['a', 'b', 'c'],
      start: t0,
      end: t0 + 20,
      overlap: 8,
    });
  });
  it('does not group spans that overlap across different parents', () => {
    const cross = model(
      events([
        span('run', 'run', undefined, 0, 100),
        span('p1', 'tool', 'run', 0, 50),
        span('p2', 'tool', 'run', 20, 100),
        span('x', 'step', 'p1', 30, 45),
        span('y', 'step', 'p2', 35, 90),
      ]),
    ).rows;
    // x and y overlap in time but have different parents; only p1 and p2 are siblings
    expect(parallelGroups(cross, t0 + 100).map((g) => g.memberIds)).toEqual([['p1', 'p2']]);
  });
  it('ignores model and wait spans that overlap a tool', () => {
    const mixed = model(
      events([
        span('run', 'run', undefined, 0, 100),
        span('a', 'tool', 'run', 0, 50),
        span('b', 'tool', 'run', 10, 40),
        span('m', 'model', 'run', 45, 90),
        span('w', 'wait', 'run', 20, 30),
      ]),
    ).rows;
    expect(parallelGroups(mixed, t0 + 100).map((g) => g.memberIds)).toEqual([['a', 'b']]);
  });
  it('never groups overlapping step spans under a case', () => {
    const steps = model(
      events([
        span('run', 'run', undefined, 0, 100),
        span('c', 'case', 'run', 0, 100),
        span('s1', 'step', 'c', 10, 30),
        span('s2', 'step', 'c', 10, 30),
        span('s3', 'step', 'c', 20, 40),
      ]),
    ).rows;
    expect(parallelGroups(steps, t0 + 100)).toEqual([]);
  });
  it('treats a running span as ending now', () => {
    const live = model(
      events([
        span('run', 'run', undefined, 0, null),
        span('a', 'tool', 'run', 0, null),
        span('b', 'tool', 'run', 100, 200),
      ]),
    ).rows;
    expect(parallelGroups(live, t0 + 500)[0]).toMatchObject({ end: t0 + 500, overlap: 100 });
  });
  it('inserts exactly one header before the first member and marks members', () => {
    const all = rows();
    const items = displayRows(all, parallelGroups(all, now));
    expect(items.filter((x) => x.type === 'group')).toHaveLength(1);
    expect(
      items.map((x) => (x.type === 'group' ? 'header' : `${x.row.span.id}:${x.groupId ?? '-'}`)),
    ).toEqual(['run:-', 'header', 't1:pg_t1', 'c1:-', 's1:-', 's2:-', 't2:pg_t1', 't3:pg_t1']);
    const header = items[1];
    expect(header).toMatchObject({ type: 'group', depth: 1, guides: [] });
    expect(groupRanges(items).get('pg_t1')).toEqual([1, 7]);
  });
  it('shows no header when the parent is collapsed', () => {
    const hidden = model(events(parallel), new Set(['run'])).rows;
    expect(displayRows(hidden, parallelGroups(hidden, now))).toHaveLength(1);
  });
});

describe('concurrency series', () => {
  const now = t0 + 20_000;
  it('peaks at 3 for three parallel tools without counting nested steps again', () => {
    const { points, peak } = concurrency(model(events(parallel)).rows, now);
    expect(peak).toBe(3);
    expect(points).toEqual([
      [t0 + 1000, 1],
      [t0 + 1500, 2],
      [t0 + 2000, 3],
      [t0 + 4000, 2],
      [t0 + 5000, 1],
      [t0 + 6000, 0],
    ]);
  });
  it('is 1 for a single tool that runs steps, and 0 without tools', () => {
    const one = model(
      events([
        span('run', 'run', undefined, 0, 100),
        span('t', 'tool', 'run', 10, 90),
        span('s', 'step', 't', 20, 30),
      ]),
    ).rows;
    expect(concurrency(one, t0 + 100).peak).toBe(1);
    expect(concurrency(model(events([span('run', 'run', undefined, 0, 1)])).rows, now)).toEqual({
      points: [],
      peak: 0,
    });
  });
  it('counts steps that are not inside a tool', () => {
    const steps = model(
      events([
        span('run', 'run', undefined, 0, 100),
        span('c', 'case', 'run', 0, 100),
        span('s1', 'step', 'c', 0, 50),
        span('s2', 'step', 'c', 10, 60),
      ]),
    ).rows;
    expect(concurrency(steps, t0 + 100).peak).toBe(2);
  });
});

describe('collapsed state', () => {
  it('toggles span ids per run in the store', async () => {
    vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => {} });
    const { useUI } = await import('../../../ui');
    useUI.getState().toggle('run_1', 'sp_a');
    useUI.getState().toggle('run_1', 'sp_b');
    useUI.getState().toggle('run_2', 'sp_a');
    expect(useUI.getState().collapsed).toEqual({ run_1: ['sp_a', 'sp_b'], run_2: ['sp_a'] });
    useUI.getState().toggle('run_1', 'sp_a');
    expect(useUI.getState().collapsed.run_1).toEqual(['sp_b']);
    vi.unstubAllGlobals();
  });
});

it('labels only a marked bash span as a research case', () => {
  expect(spanName('bash', true)).toBe('科研案例（bash）');
  expect(spanName('bash')).toBe('bash');
});
