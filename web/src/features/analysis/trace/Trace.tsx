import { useEffect, useMemo, useState, type KeyboardEvent } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { EChartsOption } from 'echarts';
import { api } from '../../../api/client';
import { Empty, Icon, Status } from '../../../components';
import { useUI } from '../../../ui';
import { theme } from '../../../theme';
import { Chart } from '../Chart';
import { CallGraphView } from '../callgraph/CallGraphView';
import {
  type DisplayRow,
  type Event,
  type Span,
  concurrency,
  displayRows,
  duration,
  groupLabel,
  groupRanges,
  kindColors,
  model,
  parallelGroups,
  spanName,
} from '../model';

const ROW = 27;
type Bar = { span: Pick<Span, 'started_at' | 'ended_at' | 'queued_at'> };
export function waterfall(
  rows: Bar[],
  now: number,
  base = Math.min(...rows.map((x) => x.span.started_at)),
) {
  return rows.map(({ span }, i) => [
    i,
    span.started_at - base,
    Math.max(span.started_at, span.ended_at ?? now) - base,
    span.queued_at == null ? -1 : span.queued_at - base,
  ]);
}
const groupOf = (item?: DisplayRow) => (item?.type === 'group' ? item.group.id : item?.groupId);

function Cells({ guides, connector }: { guides: boolean[]; connector?: 'tee' | 'elbow' | 'line' }) {
  return (
    <>
      {guides.map((line, i) => (
        <span key={i} className={`cell ${line ? 'line' : ''}`} />
      ))}
      {connector && <span className={`cell ${connector}`} />}
    </>
  );
}
export function Trace({ events }: { events: Event[] }) {
  const { span, run, collapsed, toggle, set, wide, view, setView } = useUI();
  const folded = collapsed[run];
  const hiddenIds = useMemo(() => new Set(folded), [folded]);
  const all = useMemo(() => model(events).rows, [events]);
  const { rows } = useMemo(() => model(events, hiddenIds), [events, hiddenIds]);
  const [clock, tick] = useState(Date.now);
  const [full, expand] = useState(false);
  const [hover, setHover] = useState('');
  const running =
    all.some((x) => !x.span.ended_at) &&
    !events.some((e) => e.type === 'run.finished' || e.type === 'run.interrupted');
  useEffect(() => {
    if (running) {
      const id = window.setInterval(() => tick(Date.now()), 250);
      return () => clearInterval(id);
    }
  }, [running]);
  const current =
    all.find((x) => x.span.id === span) ?? all.find((x) => x.span.kind === 'step') ?? all[0];
  useEffect(() => expand(false), [current?.span.id]);
  const detail = useQuery({
    queryKey: ['event', current?.ev.id, full],
    queryFn: () => api.detail(current!.ev.id, full),
    enabled: !!current,
  });
  if (!all.length)
    return (
      <Empty title="还没有运行轨迹">发送一条研究问题后，工具调用与证据步骤将在这里显示。</Empty>
    );
  const now = running
    ? Math.max(clock, Date.now())
    : Math.max(...all.map((x) => x.span.ended_at ?? x.span.started_at));
  const base = Math.min(...all.map((x) => x.span.started_at));
  const total = Math.max(1, Math.max(now, ...all.map((x) => x.span.ended_at ?? 0)) - base);
  const t = theme();
  const colors = kindColors(t);
  const groups = parallelGroups(rows, now);
  const items = displayRows(rows, groups);
  const ranges = groupRanges(items);
  const flow = concurrency(all, now);
  // The group (if any) whose rows are softly highlighted: hovered first, else the selected span's.
  const active =
    hover || groupOf(items.find((x) => x.type === 'span' && x.row.span.id === current.span.id));
  const barOf = items.map(() => '');
  for (const [id, [first, last]] of ranges) barOf.fill(id, first, last + 1);
  const data = waterfall(
    items.map((x) =>
      x.type === 'group' ? { span: { started_at: x.group.start, ended_at: x.group.end } } : x.row,
    ),
    now,
    base,
  );
  const option: EChartsOption = {
    animation: false,
    grid: { top: 3, bottom: 26, left: 12, right: 12 },
    tooltip: {
      confine: true,
      formatter: (p) => {
        const a = Array.isArray(p) ? p[0] : p;
        const item = items[a.dataIndex];
        if (item?.type === 'group') return groupLabel(item.group);
        const s = item?.row.span;
        return s
          ? `${duration((s.ended_at ?? Date.now()) - s.started_at)} · ${s.relation === 'inferred' ? '推断关联 · ' : ''}排队${s.queued_at == null ? '未知' : '已知'}`
          : '';
      },
    },
    xAxis: {
      type: 'value',
      min: 0,
      max: total,
      axisLabel: { color: t.axis, formatter: (v: number) => duration(v) },
      splitLine: { lineStyle: { color: t.grid, type: 'dashed' } },
    },
    yAxis: {
      type: 'category',
      inverse: true,
      data: items.map((x) => (x.type === 'group' ? x.group.id : x.row.span.id)),
      show: false,
    },
    series: [
      {
        // light band behind each group's rows over the range where two or more members overlap
        type: 'custom',
        silent: true,
        data: groups
          .filter((g) => g.overlap > 0 && ranges.has(g.id))
          .map((g) => [...ranges.get(g.id)!, g.from - base, g.to - base]),
        encode: { x: [2, 3], y: [0, 1] },
        renderItem: (_, a) => {
          const [left, top] = a.coord([a.value(2), a.value(0)]);
          const [right, bottom] = a.coord([a.value(3), a.value(1)]);
          return {
            type: 'rect',
            shape: {
              x: left,
              y: top - ROW / 2,
              width: Math.max(2, right - left),
              height: bottom - top + ROW,
            },
            style: { fill: t.accentBand },
          };
        },
      },
      {
        type: 'custom',
        data,
        encode: { x: [1, 2], y: 0 },
        renderItem: (p, a) => {
          const i = Number(a.value(0));
          const item = items[i];
          const [left, y] = a.coord([a.value(1), i]);
          const [right] = a.coord([a.value(2), i]);
          const { x, width } = p.coordSys as unknown as { x: number; width: number };
          // full-width row backdrop: highlights parallel siblings and widens the hover/click target
          const backdrop = {
            type: 'rect',
            shape: { x, y: y - ROW / 2, width, height: ROW },
            style: { fill: active && groupOf(item) === active ? t.accentSoft : 'transparent' },
          } as const;
          if (item.type === 'group')
            return {
              type: 'group',
              children: [
                backdrop,
                {
                  type: 'rect',
                  shape: { x: left, y: y - 6, width: Math.max(3, right - left), height: 12, r: 3 },
                  style: { fill: t.accentHeader, stroke: t.accent, lineWidth: 1 },
                },
              ],
            };
          const { span: s, hasChildren } = item.row;
          const thick = hasChildren ? 4 : 8;
          const color = s.status === 'error' ? t.error : colors[s.kind];
          const queued = Number(a.value(3));
          const start = queued < 0 ? Math.max(0, left - 9) : a.coord([queued, i])[0];
          return {
            type: 'group',
            children: [
              backdrop,
              {
                type: 'rect',
                shape: {
                  x: start,
                  y: y - thick / 2,
                  width: Math.max(0, left - start),
                  height: thick,
                },
                style: {
                  fill: queued < 0 ? t.queueUnknown : t.queueKnown,
                  decal:
                    queued < 0
                      ? {
                          symbol: 'rect',
                          dashArrayX: [1, 0],
                          dashArrayY: [2, 2],
                          rotation: -Math.PI / 4,
                          color: t.queueHatch,
                        }
                      : undefined,
                },
              },
              {
                type: 'rect',
                shape: {
                  x: left,
                  y: y - thick / 2,
                  width: Math.max(3, right - left),
                  height: thick,
                  r: hasChildren ? 1 : 2,
                },
                style: {
                  fill: color,
                  stroke: s.id === current.span.id ? t.accentInk : undefined,
                  lineWidth: 2,
                },
              },
            ],
          };
        },
      },
    ],
  };
  const lastLevel = flow.points.at(-1)?.[1] ?? 0;
  const strip: EChartsOption = {
    animation: false,
    silent: true,
    grid: { top: 5, bottom: 3, left: 12, right: 12 },
    xAxis: { type: 'value', min: 0, max: total, show: false },
    yAxis: { type: 'value', min: 0, max: flow.peak, show: false },
    series: [
      {
        type: 'line',
        step: 'end',
        symbol: 'none',
        data: [...flow.points.map(([t, n]) => [t - base, n]), [total, lastLevel]],
        lineStyle: { color: t.accent, width: 1.5 },
        areaStyle: { color: t.accentStrip },
      },
    ],
  };
  const itemAt = (value: unknown) => (Array.isArray(value) ? items[Number(value[0])] : undefined);
  const selected = detail.data?.data ?? {};
  const safeSpan = [
    selected.span,
    ...(Array.isArray(selected.steps) ? selected.steps : []),
    ...(Array.isArray(selected.closed_spans) ? selected.closed_spans : []),
  ].find((s) => s && s.id === current.span.id);
  const details = safeSpan?.data ?? {};
  const key = (e: KeyboardEvent, id: string, open: boolean, expandable: boolean) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      set({ span: id });
    } else if (expandable && e.key === (open ? 'ArrowLeft' : 'ArrowRight')) {
      e.preventDefault();
      toggle(run, id);
    }
  };
  return (
    <div className="analysis-content">
      <div className="section-heading">
        <div>
          <span className="eyebrow">{view === 'graph' ? 'CALL GRAPH' : 'EXECUTION TIMELINE'}</span>
          <h3>{view === 'graph' ? '调用图' : '调用树与瀑布图'}</h3>
        </div>
        <span className="count">{all.length} 个节点</span>
      </div>
      <div className="segmented" role="group" aria-label="轨迹视图">
        {(
          [
            ['timeline', '时间线'],
            ['graph', '调用图'],
          ] as const
        ).map(([id, name]) => (
          <button
            key={id}
            aria-pressed={view === id}
            className={view === id ? 'active' : ''}
            onClick={() => setView(id)}
          >
            {name}
          </button>
        ))}
      </div>
      {view === 'graph' ? (
        <CallGraphView rows={rows} all={all} now={now} current={current.span.id} run={run} />
      ) : (
        <>
          <div className={`timeline ${wide ? 'wide' : ''}`}>
            <div className="timeline-head">
              <span>调用树</span>
              <span>相对耗时</span>
            </div>
            <div className="timeline-inner">
              {flow.peak > 1 && (
                <>
                  <div className="strip-label">
                    <span>并发</span>
                    <b>峰值并发 {flow.peak}</b>
                  </div>
                  <Chart label="并发数量" height={36} option={strip} />
                </>
              )}
              <div className="tree-rows" role="tree">
                {items.map((item, idx) => {
                  const id = groupOf(item);
                  const bar = barOf[idx] ? 'in-group' : '';
                  const mark = `${id && id === active ? 'lit' : ''} ${bar}`;
                  const hoverProps = {
                    onMouseEnter: () => setHover(id ?? ''),
                    onMouseLeave: () => setHover(''),
                  };
                  if (item.type === 'group')
                    return (
                      <div
                        key={item.group.id}
                        className={`tree-row group-head ${mark}`}
                        {...hoverProps}
                      >
                        <Cells guides={item.guides} connector="line" />
                        <span className="label">{groupLabel(item.group)}</span>
                      </div>
                    );
                  const { span: s, depth, guides, hasChildren, isLast } = item.row;
                  const open = !hiddenIds.has(s.id);
                  return (
                    <div
                      key={s.id}
                      role="treeitem"
                      tabIndex={0}
                      aria-level={depth + 1}
                      aria-selected={s.id === current.span.id}
                      aria-expanded={hasChildren ? open : undefined}
                      className={`tree-row ${s.id === current.span.id ? 'chosen' : ''} ${s.relation === 'inferred' ? 'inferred' : ''} ${mark}`}
                      title={`${s.label}${s.relation === 'inferred' ? ' · 推断关联' : ''}`}
                      onClick={() => set({ span: s.id })}
                      onKeyDown={(e) => key(e, s.id, open, hasChildren)}
                      {...hoverProps}
                    >
                      <span
                        className={`lead ${hasChildren ? 'clickable' : ''}`}
                        onClick={
                          hasChildren
                            ? (e) => {
                                e.stopPropagation();
                                toggle(run, s.id);
                              }
                            : undefined
                        }
                      >
                        <Cells
                          guides={guides}
                          connector={depth ? (isLast ? 'elbow' : 'tee') : undefined}
                        />
                        {hasChildren && (
                          <span className={`cell tog ${open ? 'open' : ''}`}>
                            <button
                              type="button"
                              tabIndex={-1}
                              className="toggle"
                              aria-label={open ? '折叠子节点' : '展开子节点'}
                            >
                              <Icon name="chevron" size={16} />
                            </button>
                          </span>
                        )}
                      </span>
                      <i style={{ background: colors[s.kind] }} />
                      <span className="label">{spanName(s.label, s.data?.case_tool === true)}</span>
                    </div>
                  );
                })}
              </div>
              <Chart
                label="执行时间瀑布图"
                height={items.length * ROW + 29}
                option={option}
                onClick={(value) => {
                  const item = itemAt(value);
                  if (item?.type === 'span') set({ span: item.row.span.id });
                }}
                onHover={(value) => setHover(groupOf(itemAt(value)) ?? '')}
              />
            </div>
          </div>
          <div className="legend-line">
            <span>
              <i className="solid" /> 执行
            </span>
            <span>
              <i className="striped" /> 排队未知
            </span>
            <span>
              <i className="dash" /> 推断关联
            </span>
            <span>
              <i className="group" /> 并行组
            </span>
          </div>
        </>
      )}
      <div className="section-heading detail-title">
        <div>
          <span className="eyebrow">STEP INSPECTOR</span>
          <h3>步骤详情</h3>
        </div>
        <Status status={current.span.status} />
      </div>
      <div className="detail-card">
        <strong>{spanName(current.span.label, current.span.data?.case_tool === true)}</strong>
        <div className="detail-meta">
          <span>
            <Icon name="clock" size={14} />{' '}
            {duration(Math.max(0, (current.span.ended_at ?? Date.now()) - current.span.started_at))}
          </span>
          {details.agent_id && <span>{String(details.agent_id)}</span>}
          {details.priority != null && <span>优先级 {String(details.priority)}</span>}
          {Number(details.clock_offset_ms) !== 0 && details.clock_offset_ms != null && (
            <span>
              已校正云端时钟 {Number(details.clock_offset_ms) > 0 ? '+' : '-'}
              {Math.abs(Number(details.clock_offset_ms))} ms
            </span>
          )}
        </div>
        {['reason', 'input', 'output', 'error', 'summary'].map((k) =>
          details[k] != null && details[k] !== '' ? (
            <div className="detail-field" key={k}>
              <b>
                {
                  {
                    reason: '路由理由',
                    input: '输入',
                    output: '输出',
                    error: '错误',
                    summary: '摘要',
                  }[k]
                }
              </b>
              <div>
                {typeof details[k] === 'string' ? details[k] : JSON.stringify(details[k], null, 2)}
              </div>
            </div>
          ) : null,
        )}
        {detail.error && <p className="error">{detail.error.message}</p>}
        <details>
          <summary>查看脱敏 JSON</summary>
          <pre>{safeSpan ? JSON.stringify(safeSpan, null, 2) : '正在读取详情…'}</pre>
          <button className="text-button" onClick={() => expand(!full)}>
            {full ? '显示截断内容' : '展开完整本地内容'}
          </button>
        </details>
        {current.span.kind === 'step' && (
          <button className="text-button" onClick={() => set({ tab: 'state', run })}>
            查看此步状态 <Icon name="arrow" size={14} />
          </button>
        )}
      </div>
    </div>
  );
}
