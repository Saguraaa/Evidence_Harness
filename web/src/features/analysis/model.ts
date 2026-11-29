import type { S } from '../../api/client';
import { theme, type Theme } from '../../theme';
export type Span = S['Span'];
export type Event = S['Event'];
export type Case = S['CaseSnapshot'];
export function record(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}
export type AskOption = { label: string; description: string };
export type AskQuestion = {
  question: string;
  header: string;
  multi_select: boolean;
  options: AskOption[];
};
export type Ask = {
  request_id: string;
  source: S['ResumeRequest']['source'];
  questions: AskQuestion[];
};
// ev.data.payload is the official InvokeChat event object, stored as received.
export function raw<T>(ev: Event): T {
  return (ev.data as { payload: T }).payload;
}
export function delta(ev: Event): string {
  return raw<{ content: string }>(ev).content;
}
export function ask(ev: Event): Ask {
  return raw<Ask>(ev);
}
// Span-kind colors shared by the timeline and the call graph.
export const kindColors = (t: Theme = theme()): Record<string, string> => ({
  run: t.run,
  tool: t.tool,
  case: t.case,
  step: t.step,
  model: t.model,
  wait: t.wait,
  session: t.session,
});
export const actionNames: Record<string, string> = {
  SEARCH_SUPPORT: '检索支持证据',
  SEARCH_COUNTER: '检索反证',
  RUN_METHOD_AUDIT: '审查方法',
  RESOLVE_CONFLICT: '解释冲突',
  FINAL_SYNTHESIS: '合成判断',
  DECOMPOSE_CLAIM: '拆解论断',
  DECOMPOSE_CLAIMS: '拆解论断',
  RETRIEVE_EVIDENCE: '检索证据',
  VERIFY_EVIDENCE: '核验证据',
  SEARCH_COUNTER_EVIDENCE: '检索反证',
  ANALYZE_CONFLICT: '分析冲突',
  CHECK_CONDITIONS: '检查适用条件',
  SYNTHESIZE: '合成判断',
  AUDIT_METHOD: '审查方法',
  AUDIT_DATASET: '审查数据集',
};
export const spanName = (label: string, caseTool = false) =>
  label === 'bash' && caseTool ? '科研案例（bash）' : actionNames[label] || label;
export type Row = {
  span: Span;
  ev: Event;
  depth: number;
  hasChildren: boolean;
  isLast: boolean;
  // One entry per ancestor strictly between the root and this row's parent (depths 1..depth-1):
  // true when that ancestor still has a following sibling, i.e. a vertical guide line passes by.
  guides: boolean[];
};
const byStart = (a: { span: Span }, b: { span: Span }) =>
  a.span.started_at - b.span.started_at ||
  (a.span.id < b.span.id ? -1 : a.span.id > b.span.id ? 1 : 0);
export function model(events: Event[], collapsed: ReadonlySet<string> = new Set()) {
  const latest = new Map<string, { span: Span; ev: Event }>();
  const cases: Case[] = [];
  for (const ev of events) {
    const data = ev.data ?? {};
    const spans = [
      ...(data.span ? [data.span] : []),
      ...(Array.isArray(data.steps) ? data.steps : []),
      ...(Array.isArray(data.closed_spans) ? data.closed_spans : []),
    ];
    for (const raw of spans) {
      const span = raw as Span;
      latest.set(span.id, { span, ev });
    }
    if (ev.type === 'case.fetched' && data.snapshot) cases.push(data.snapshot as Case);
  }
  const children = new Map<string | undefined, { span: Span; ev: Event }[]>();
  for (const x of latest.values()) {
    const key = x.span.parent_span_id || undefined;
    children.set(key, [...(children.get(key) ?? []), x]);
  }
  for (const list of children.values()) list.sort(byStart);
  const rows: Row[] = [];
  const visit = (id: string | undefined, depth: number, guides: boolean[]) => {
    const list = children.get(id) ?? [];
    list.forEach((x, i) => {
      const isLast = i === list.length - 1;
      const hasChildren = children.has(x.span.id);
      rows.push({ ...x, depth, hasChildren, isLast, guides });
      if (hasChildren && !collapsed.has(x.span.id))
        visit(x.span.id, depth + 1, depth > 0 ? [...guides, !isLast] : guides);
    });
  };
  visit(undefined, 0, []);
  return { rows, cases };
}
export type ParallelGroup = {
  id: string;
  parentId: string;
  memberIds: string[];
  start: number;
  end: number;
  // total ms during which at least two members run at the same time
  overlap: number;
  // first and last instant with at least two members running (equal to start when there is none)
  from: number;
  to: number;
};
const finish = (s: Span, now: number) => Math.max(s.started_at, s.ended_at ?? now);
type Segment = { from: number; to: number; n: number };
// Sweeps [start, end] intervals into maximal segments with a constant, non-zero running count.
function sweep(intervals: [number, number][]): Segment[] {
  const edges = intervals.flatMap(([a, b]) => [
    [a, 1],
    [b, -1],
  ]);
  edges.sort((a, b) => a[0] - b[0]);
  const segments: Segment[] = [];
  let n = 0;
  let prev = 0;
  for (let i = 0; i < edges.length;) {
    const t = edges[i][0];
    if (n > 0 && t > prev) segments.push({ from: prev, to: t, n });
    for (; i < edges.length && edges[i][0] === t; i++) n += edges[i][1];
    prev = t;
  }
  return segments;
}
// Direct tool/case siblings whose intervals overlap (transitively) form one group; only groups of
// two or more are returned. Step spans are never members: MAS runs its steps strictly one after
// another, so an apparent overlap between steps is a clock-conversion artifact (end is the cloud
// wall-clock stamp, start is end minus a perf_counter latency). Model and wait spans are excluded
// too (a model call streaming while tools finish is not a parallel call), and root rows have no
// parent so they are never grouped.
const parallelKinds = new Set<string>(['tool', 'case']);
export function parallelGroups(rows: Row[], now: number): ParallelGroup[] {
  const siblings = new Map<string, Row[]>();
  for (const r of rows) {
    const parent = r.span.parent_span_id;
    if (parent && parallelKinds.has(r.span.kind))
      siblings.set(parent, [...(siblings.get(parent) ?? []), r]);
  }
  const groups: ParallelGroup[] = [];
  const close = (parentId: string, members: Row[], end: number) => {
    if (members.length < 2) return;
    const heavy = sweep(members.map((r) => [r.span.started_at, finish(r.span, now)])).filter(
      (x) => x.n >= 2,
    );
    const start = members[0].span.started_at;
    groups.push({
      id: `pg_${members[0].span.id}`,
      parentId,
      memberIds: members.map((r) => r.span.id),
      start,
      end,
      overlap: heavy.reduce((a, x) => a + x.to - x.from, 0),
      from: heavy[0]?.from ?? start,
      to: heavy.at(-1)?.to ?? start,
    });
  };
  for (const [parentId, list] of siblings) {
    let members: Row[] = [];
    let end = 0;
    for (const r of [...list].sort(byStart)) {
      if (members.length && r.span.started_at >= end) {
        close(parentId, members, end);
        members = [];
      }
      end = members.length ? Math.max(end, finish(r.span, now)) : finish(r.span, now);
      members.push(r);
    }
    close(parentId, members, end);
  }
  return groups.sort((a, b) => a.start - b.start || (a.id < b.id ? -1 : 1));
}
export function groupLabel(g: ParallelGroup) {
  return `并行 ×${g.memberIds.length} · 重叠 ${(g.overlap / 1000).toFixed(2)}s`;
}
// Step series of concurrent tool/step spans: [t, n] means n spans run from t until the next point.
// A tool or step nested inside another tool or step is not counted again, so one tool that runs its
// case steps still counts as 1.
export function concurrency(rows: Row[], now: number) {
  const spans = new Map(rows.map((r) => [r.span.id, r.span]));
  const counted = (s: Span) => s.kind === 'tool' || s.kind === 'step';
  const nested = (s: Span) => {
    for (let p = spans.get(s.parent_span_id ?? ''); p; p = spans.get(p.parent_span_id ?? ''))
      if (counted(p)) return true;
    return false;
  };
  const segments = sweep(
    rows
      .filter((r) => counted(r.span) && !nested(r.span))
      .map((r): [number, number] => [r.span.started_at, finish(r.span, now)]),
  );
  const points: [number, number][] = [];
  segments.forEach((x, i) => {
    points.push([x.from, x.n]);
    if (segments[i + 1]?.from !== x.to) points.push([x.to, 0]);
  });
  return { points, peak: Math.max(0, ...segments.map((x) => x.n)) };
}
export type DisplayRow =
  | { type: 'span'; row: Row; groupId?: string }
  | { type: 'group'; group: ParallelGroup; depth: number; guides: boolean[] };
// Interleaves one header row immediately before the first member of each parallel group.
export function displayRows(rows: Row[], groups: ParallelGroup[]): DisplayRow[] {
  const owner = new Map<string, ParallelGroup>();
  for (const g of groups) for (const id of g.memberIds) owner.set(id, g);
  const opened = new Set<string>();
  const items: DisplayRow[] = [];
  for (const row of rows) {
    const group = owner.get(row.span.id);
    if (group && !opened.has(group.id)) {
      opened.add(group.id);
      items.push({ type: 'group', group, depth: row.depth, guides: row.guides });
    }
    items.push({ type: 'span', row, groupId: group?.id });
  }
  return items;
}
// Display-row index range [first, last] of each group: its header through the last member's
// visible descendants.
export function groupRanges(items: DisplayRow[]) {
  const ranges = new Map<string, [number, number]>();
  items.forEach((x, i) => {
    if (x.type === 'group') ranges.set(x.group.id, [i, i]);
  });
  const depth = (x: DisplayRow) => (x.type === 'span' ? x.row.depth : x.depth);
  items.forEach((x, i) => {
    if (x.type !== 'span' || !x.groupId) return;
    let last = i;
    while (last + 1 < items.length && depth(items[last + 1]) > x.row.depth) last++;
    const range = ranges.get(x.groupId)!;
    range[1] = Math.max(range[1], last);
  });
  return ranges;
}
export function badge(events: Event[]) {
  const cases = events
    .filter((e) => e.type === 'case.fetched')
    .map((e) => e.data?.snapshot as Case);
  const matched = new Set(cases.map((c) => c.case_id));
  const bad = new Set(
    events.filter((e) => e.type === 'case.unreachable').map((e) => e.data?.case_id),
  );
  const terminal = events.some((e) => e.type === 'run.finished' || e.type === 'run.interrupted');
  const running =
    events.some(
      (e) =>
        e.type === 'case.detected' &&
        !matched.has(String(e.data?.case_id)) &&
        !bad.has(e.data?.case_id),
    ) ||
    (!terminal &&
      model(events).rows.some((x) => x.span.kind === 'case' && x.span.status === 'running'));
  if (running) return '检索中';
  if (bad.size) return '不可达';
  if (cases.length) {
    const n = cases.reduce((a, c) => a + c.evidence.length, 0);
    return n ? `+${n} 证据` : '零命中';
  }
  return '';
}
export function duration(ms: number) {
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(2)} s`;
}
