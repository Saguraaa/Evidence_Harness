import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { type ElementDefinition } from 'cytoscape';
import { api, type S } from '../../../api/client';
import { Empty, Icon } from '../../../components';
import { useUI } from '../../../ui';
import { theme, type Theme } from '../../../theme';
import { measureText } from '../callgraph/box';
import { record } from '../model';
import { edgeNames as edges, kindNames as labels, tipText } from './focus';
import { clearFocus, createNetwork, fitOverview, showFocus, type Network } from './network';

const palette = (t: Theme = theme()) => ({
  Answer: t.gAnswer,
  Claim: t.gClaim,
  Excerpt: t.gExcerpt,
  Source: t.gSource,
  Step: t.gStep,
});
// Overview elements: kind-colored dots without node labels (positions come from network.ts).
export function elements(g: S['Graph'], colors = palette()): ElementDefinition[] {
  return [
    ...(g.nodes ?? []).map((n) => ({
      data: {
        id: n.id,
        kind: n.kind,
        color: colors[n.kind],
        category: labels[n.kind],
        tip: tipText(n),
      },
    })),
    ...(g.edges ?? []).map((e) => ({
      data: {
        id: `${e.kind}|${e.source}|${e.target}`,
        source: e.source,
        target: e.target,
        kind: e.kind,
        label: edges[e.kind] ?? e.kind,
        dy: 0,
      },
    })),
  ];
}
type Tip = { x: number; y: number; text: string };
export function GraphView() {
  const { run, task, focus, select, wide } = useUI();
  const [scope, setScope] = useState<'run' | 'workspace'>('run');
  // '' is the overview; otherwise the node shown as a card with its direct neighbors
  const [selected, setSelected] = useState('');
  const [tip, setTip] = useState<Tip | null>(null);
  const el = useRef<HTMLDivElement>(null);
  const net = useRef<Network | null>(null);
  const fresh = useRef(false);
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ['graph', scope, scope === 'run' ? run : task],
    queryFn: () => (scope === 'run' ? api.snapshot(run) : api.graph(task)),
    enabled: !!(scope === 'run' ? run : task),
  });
  const graph = query.data;
  const hasNodes = !!graph?.nodes?.length;
  const contents = useMemo(() => (graph ? elements(graph) : []), [graph]);
  const colors = palette();
  useEffect(() => {
    if (!el.current || !graph || !contents.length) return;
    const n = createNetwork(el.current, contents, graph);
    const { cy } = n;
    net.current = n;
    fresh.current = true;
    // a drag is not a tap: the gesture that moved a node never changes the focus
    let dragged = false;
    cy.on('tapstart', () => {
      dragged = false;
    });
    cy.on('grab', () => setTip(null));
    cy.on('drag', () => {
      dragged = true;
    });
    cy.on('tap', 'node', (e) => {
      if (dragged) return;
      setTip(null);
      setSelected(e.target.id());
    });
    cy.on('tap', (e) => {
      if (e.target === cy && !dragged) setSelected('');
    });
    cy.on('mouseover', 'node', (e) => {
      if (e.target.hasClass('card')) return;
      const at = e.target.renderedPosition();
      setTip({
        x: at.x,
        y: at.y - e.target.renderedOuterHeight() / 2 - 6,
        text: String(e.target.data('tip')),
      });
    });
    cy.on('mouseout', 'node', () => setTip(null));
    cy.on('viewport', () => setTip(null));
    const ro = new ResizeObserver(() => {
      cy.resize();
      fitOverview(n);
    });
    ro.observe(el.current);
    return () => {
      ro.disconnect();
      net.current = null;
      cy.destroy();
      setTip(null);
    };
  }, [contents]);
  // Focus mode follows `selected`; a freshly built network is put into place without animation.
  useEffect(() => {
    const n = net.current;
    if (!n || !graph) return;
    const animate = !fresh.current;
    fresh.current = false;
    if (selected && n.cy.getElementById(selected).nonempty()) {
      if (n.applied !== selected) showFocus(n, selected, graph, measureText, animate);
    } else if (n.applied) clearFocus(n, animate);
  }, [selected, contents, graph]);
  useEffect(() => {
    if (!selected) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      const target = e.target as HTMLElement | null;
      if (target && /^(SELECT|INPUT|TEXTAREA)$/.test(target.tagName)) return;
      setSelected('');
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [selected]);
  const confirm = useMutation({
    mutationFn: (edge: NonNullable<S['Graph']['edges']>[number]) =>
      api.equivalent(task, { contract_version: '1.0', first: edge.source, second: edge.target }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['graph', 'workspace', task] }),
  });
  const nodes = graph?.nodes ?? [];
  const focused = !!selected && nodes.some((n) => n.id === selected);
  const node =
    nodes.find((n) => n.id === selected) ?? nodes.find((n) => n.kind === 'Excerpt') ?? nodes[0];
  const data = node?.data ?? {};
  const note = record(data.provenance).verification_note;
  const linkRun = async () => {
    if (!data.span_id) return;
    const id = String(data.run_id ?? run);
    if (id !== run) {
      const row = await api.run(id);
      select(task, row.conversation_id, id);
    }
    focus(id, String(data.span_id));
  };
  const url = typeof data.url === 'string' && /^https?:\/\//i.test(data.url) ? data.url : null;
  return (
    <div className="analysis-content">
      <div className="section-heading">
        <div>
          <span className="eyebrow">EVIDENCE RELATIONSHIPS</span>
          <h3>资料图谱</h3>
        </div>
        {graph && <span className="count">{nodes.length} 节点</span>}
      </div>
      <div className="segmented">
        <button
          className={scope === 'run' ? 'active' : ''}
          onClick={() => {
            setSelected('');
            setScope('run');
          }}
        >
          本轮快照
        </button>
        <button
          className={scope === 'workspace' ? 'active' : ''}
          onClick={() => {
            setSelected('');
            setScope('workspace');
          }}
        >
          工作区累积
        </button>
      </div>
      {hasNodes ? (
        <>
          <div className="network-wrap">
            <div className={`network ${wide ? 'wide' : ''}`} ref={el} aria-label="资料关系网络" />
            {tip && (
              <div className="graph-tip" style={{ left: tip.x, top: tip.y }} role="tooltip">
                {tip.text}
              </div>
            )}
            {focused && (
              <button className="small-button graph-back" onClick={() => setSelected('')}>
                返回全图
              </button>
            )}
          </div>
          <div className="legend-line graph-legend">
            {Object.entries(labels).map(([kind, label]) => (
              <span key={kind}>
                <i style={{ background: colors[kind as keyof typeof colors] }} />
                {label}
              </span>
            ))}
          </div>
          <label className="node-select">
            检查节点
            <select value={node?.id ?? ''} onChange={(e) => setSelected(e.target.value)}>
              {nodes.map((n) => (
                <option value={n.id} key={n.id}>
                  {labels[n.kind]} · {n.label}
                </option>
              ))}
            </select>
          </label>
        </>
      ) : (
        <Empty icon="graph" title={query.isPending ? '正在加载图谱' : '暂无资料节点'}>
          {query.error?.message ?? '当前还没有可展示的案例账本。'}
        </Empty>
      )}
      {node && (
        <div className="detail-card">
          <span className="eyebrow">{labels[node.kind]}</span>
          <h4>{node.label}</h4>
          {!!data.source_id && (
            <div className="detail-meta">Source ID · {String(data.source_id)}</div>
          )}
          {!!data.quote && <blockquote>{String(data.quote)}</blockquote>}
          {node.kind === 'Excerpt' && (
            <>
              <div className="detail-meta">
                页码 {String(data.page ?? '未知')} · 章节 {String(data.section ?? '未知')}
              </div>
              <div className="detail-meta">
                立场 {String(data.stance ?? '未知')} · 核验{' '}
                {String(data.verification_status ?? '未知')}
              </div>
              {!!note && <p>{String(note)}</p>}
            </>
          )}
          {!!data.span_id && (
            <button className="text-button" onClick={() => void linkRun()}>
              定位核验步骤（推断） <Icon name="arrow" size={14} />
            </button>
          )}
          {url && (
            <a className="text-button" href={url} target="_blank" rel="noreferrer">
              打开原文 <Icon name="external" size={14} />
            </a>
          )}
          <div className="graph-relations">
            {(graph?.edges ?? [])
              .filter((e) => e.source === node.id || e.target === node.id)
              .map((e) => {
                const other = nodes.find(
                  (n) => n.id === (e.source === node.id ? e.target : e.source),
                );
                return (
                  <div key={`${e.source}${e.target}${e.kind}`}>
                    <span>
                      {edges[e.kind] ?? e.kind} ·{' '}
                      <button
                        className="text-button"
                        onClick={() => other && setSelected(other.id)}
                      >
                        {other?.label}
                      </button>
                    </span>
                    {scope === 'workspace' && e.kind === 'similar' && (
                      <button
                        className="small-button"
                        onClick={() => confirm.mutate(e)}
                        disabled={confirm.isPending}
                      >
                        确认等价
                      </button>
                    )}
                  </div>
                );
              })}
          </div>
          {confirm.error && (
            <p role="alert" className="error">
              {confirm.error.message}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
