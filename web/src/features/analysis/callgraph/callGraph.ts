import { actionNames, parallelGroups, record, spanName, type Row, type Span } from '../model';

export type GraphNode = {
  id: string;
  // 'span' nodes are selectable; fork/join are tiny junction dots
  kind: 'span' | 'fork' | 'join';
  span?: Span;
  label: string;
  // second line under the name: the span's most telling input value, a few characters at most
  short: string;
  // text beside a junction, e.g. 并行 ×3
  note: string;
  inferred: boolean;
  // has children in the full tree
  expandable: boolean;
  // has children, but none of them is visible
  collapsed: boolean;
};
export type GraphEdge = {
  id: string;
  source: string;
  target: string;
  // call: parent invoked child; sequence: previous sibling finished, then this one
  type: 'call' | 'sequence';
  label: string;
  // the target's relation to its parent is inferred, not observed
  inferred: boolean;
};

const LIMIT = 40;
const SHORT = 16;
const clip = (text: string, limit = LIMIT) => {
  const flat = text.replace(/\s+/g, ' ').trim();
  return flat.length > limit ? flat.slice(0, limit - 1) + '…' : flat;
};
const compact = (value: unknown) => {
  if (value == null || value === '') return '';
  return clip(typeof value === 'string' ? value : JSON.stringify(value));
};
// Short summary of a span's input, shown on the edge that leads to it; the full input stays in the
// step inspector.
export function inputSummary(span: Span) {
  const data = record(span.data);
  switch (span.kind) {
    case 'tool':
      return compact(data.input);
    case 'case':
      return compact(data.scenario);
    case 'step':
      return compact(actionNames[String(data.action ?? span.label)] ?? data.action ?? span.label);
    case 'model':
      return compact(span.label);
    default:
      return '';
  }
}

const preferred = ['question', 'query', 'path', 'case_id', 'evidence_id'];
const text = (v: unknown) => (typeof v === 'string' || typeof v === 'number' ? String(v) : '');
// Node subtitle: for a tool the single most informative argument value (preferred keys first,
// else the first string value); case -> scenario; model -> model name; step -> nothing, because
// its name already says the action.
export function subtitle(span: Span) {
  const data = record(span.data);
  switch (span.kind) {
    case 'tool': {
      const input = data.input;
      if (typeof input === 'string') return clip(input, SHORT);
      const args = record(input);
      const key =
        preferred.find((k) => text(args[k])) ??
        Object.keys(args).find((k) => typeof args[k] === 'string' && args[k]);
      return key ? clip(text(args[key]), SHORT) : '';
    }
    case 'case':
      return clip(text(data.scenario), SHORT);
    case 'model':
      return clip(span.label, SHORT);
    default:
      return '';
  }
}

type Segment = { start: number; members: Row[] };
// Visible children of one parent, as consecutive segments ordered by start: each parallel group
// (same rule as the timeline's parallelGroups) is one segment, every other child is a singleton.
function segments(children: Row[], groupOf: Map<string, string[]>): Segment[] {
  const byId = new Map(children.map((r) => [r.span.id, r]));
  const taken = new Set<string>();
  const list: Segment[] = [];
  for (const ids of groupOf.values()) {
    const members = ids.flatMap((id) => byId.get(id) ?? []);
    members.forEach((r) => taken.add(r.span.id));
    if (members.length) list.push({ start: members[0].span.started_at, members });
  }
  for (const r of children)
    if (!taken.has(r.span.id)) list.push({ start: r.span.started_at, members: [r] });
  return list.sort(
    (a, b) =>
      a.start - b.start ||
      (a.members[0].span.id < b.members[0].span.id
        ? -1
        : a.members[0].span.id > b.members[0].span.id
          ? 1
          : 0),
  );
}

// Builds the node/edge lists of the call graph from visible timeline rows (collapsed subtrees are
// already absent from rows). Call edges run parent -> child; sequence edges run sibling -> sibling.
// A parallel segment is wrapped in fork/join junctions (the parent itself is the fork when the
// segment is the parent's first), so no sequence edge ever connects two members of one group.
export function callGraph(rows: Row[], now: number) {
  const nodes: GraphNode[] = [];
  const edges: GraphEdge[] = [];
  const ids = new Set(rows.map((r) => r.span.id));
  const children = new Map<string, Row[]>();
  for (const r of rows) {
    const parent = r.span.parent_span_id;
    if (parent && ids.has(parent)) children.set(parent, [...(children.get(parent) ?? []), r]);
  }
  const groups = new Map<string, Map<string, string[]>>();
  for (const g of parallelGroups(rows, now)) {
    const byParent = groups.get(g.parentId) ?? new Map<string, string[]>();
    byParent.set(g.id, g.memberIds);
    groups.set(g.parentId, byParent);
  }
  const link = (source: string, target: string, type: GraphEdge['type'], row?: Row) =>
    edges.push({
      id: `${type}|${source}|${target}`,
      source,
      target,
      type,
      label: row ? inputSummary(row.span) : '',
      inferred: row?.span.relation === 'inferred',
    });
  const junction = (kind: 'fork' | 'join', id: string, note: string) =>
    nodes.push({
      id: `${kind}_${id}`,
      kind,
      label: '',
      short: '',
      note,
      inferred: false,
      expandable: false,
      collapsed: false,
    });
  const visit = (row: Row) => {
    const own = children.get(row.span.id) ?? [];
    nodes.push({
      id: row.span.id,
      kind: 'span',
      span: row.span,
      label: spanName(row.span.label, row.span.data?.case_tool === true),
      short: subtitle(row.span),
      note: '',
      inferred: row.span.relation === 'inferred',
      expandable: row.hasChildren,
      collapsed: row.hasChildren && !own.length,
    });
    // tail: the node(s) the next segment hangs off; null means the parent (nothing visited yet)
    let tail: string | null = null;
    for (const seg of segments(own, groups.get(row.span.id) ?? new Map())) {
      const [first] = seg.members;
      const pair = seg.members.length > 1;
      const note = `并行 ×${seg.members.length}`;
      // a parallel segment that follows another segment gets a fork; as the first it hangs off the parent
      let from: string = tail ?? row.span.id;
      if (pair && tail) {
        junction('fork', first.span.id, note);
        link(tail, `fork_${first.span.id}`, 'sequence');
        from = `fork_${first.span.id}`;
      }
      const type = tail ? 'sequence' : 'call';
      for (const member of seg.members) {
        link(from, member.span.id, type, member);
        visit(member);
      }
      if (pair) {
        junction('join', first.span.id, tail ? '' : note);
        for (const member of seg.members) link(member.span.id, `join_${first.span.id}`, 'sequence');
        tail = `join_${first.span.id}`;
      } else tail = first.span.id;
    }
  };
  for (const row of rows)
    if (!row.span.parent_span_id || !ids.has(row.span.parent_span_id)) visit(row);
  return { nodes, edges };
}
