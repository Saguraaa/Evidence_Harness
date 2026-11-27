import { useMemo, useState } from 'react';
import type { S } from '../../../api/client';
import { useUI } from '../../../ui';
import { theme, type Theme } from '../../../theme';
import { Empty, Icon } from '../../../components';
import { Chart } from '../Chart';
import { model, type Case, type Event, duration } from '../model';

export const metrics = {
  C: ['evidence_coverage', '证据覆盖'],
  C_v: ['verified_evidence_coverage', '已核验覆盖'],
  Q: ['evidence_quality', '证据质量'],
  Q_v: ['verified_evidence_quality', '已核验质量'],
  X: ['contradiction_level', '矛盾程度'],
  K: ['condition_completeness', '条件完备度'],
  M: ['condition_match', '条件匹配'],
  R: ['decision_risk', '决策风险'],
  U: ['uncertainty', '不确定性'],
  D_c: ['claim_evidence_debt', '最大论断债务'],
  N_u: ['unverified_evidence_count', '未核验证据数'],
  N_r: ['rejected_evidence_count', '拒绝证据数'],
  H: ['human_review_required', '人工复核'],
  B: ['remaining_calls', '剩余调用'],
} as const;
type Metric = keyof typeof metrics;
export const metricKeys = Object.keys(metrics) as Metric[];
// The overview shows one small chart per metric, in these groups (each metric exactly once).
export const metricGroups: readonly { title: string; metrics: readonly Metric[] }[] = [
  { title: '覆盖/质量', metrics: ['C', 'C_v', 'Q', 'Q_v'] },
  { title: '条件', metrics: ['K', 'M', 'X'] },
  { title: '风险', metrics: ['R', 'U', 'D_c', 'H'] },
  { title: '计数与预算', metrics: ['N_u', 'N_r', 'B'] },
];
const hints: Partial<Record<Metric, string>> = { D_c: '取各论断债务的最大值' };
const hover = (k: Metric) => (hints[k] ? `${metrics[k][1]}：${hints[k]}` : metrics[k][1]);
export function points(c: Case, key: Metric) {
  const value = (s: S['StateVector']) => {
    const raw = s[metrics[key][0]];
    return typeof raw === 'boolean'
      ? Number(raw)
      : typeof raw === 'number'
        ? raw
        : raw && Object.keys(raw).length
          ? Math.max(...Object.values(raw))
          : null;
  };
  if (!c.trace.length) return [];
  const [first] = c.trace;
  const start = Date.parse(first.timestamp) - first.latency_ms;
  return [
    { t: 0, v: value(first.state_before), step: null, state: first.state_before },
    ...c.trace.map((s) => ({
      t: Date.parse(s.timestamp) - start,
      v: value(s.state_after),
      step: s.step,
      state: s.state_after,
    })),
  ];
}
type Points = ReturnType<typeof points>;
const categoriesOf = (data: Points) =>
  data.map((point) => (point.step == null ? '初始' : String(point.step)));
export function stateChartOption(
  data: Points,
  metric: Metric,
  selectedStep?: number,
  t: Theme = theme(),
) {
  const categories = categoriesOf(data);
  return {
    animation: false,
    grid: { left: 42, right: 23, top: 16, bottom: 38 },
    xAxis: {
      type: 'category' as const,
      data: categories,
      boundaryGap: false,
      name: '步骤',
      nameLocation: 'middle' as const,
      nameGap: 25,
      axisLabel: { color: t.axis },
    },
    yAxis: {
      type: 'value' as const,
      min: 0,
      axisLabel: { color: t.axis },
      splitLine: { lineStyle: { color: t.grid, type: 'dashed' as const } },
    },
    tooltip: { trigger: 'item' as const, confine: true },
    series: [
      {
        type: 'line' as const,
        name: metrics[metric][1],
        step: 'end' as const,
        connectNulls: false,
        showSymbol: true,
        symbolSize: 8,
        itemStyle: { color: t.state },
        lineStyle: { width: 2.5 },
        data: data.map((point, index) => ({
          value: [categories[index], point.v],
          name: `${point.step == null ? '初始' : `步骤 ${point.step}`} · ${duration(point.t)}${point.v == null ? ' · 未知' : ''}`,
          step: point.step,
          symbolSize: point.step != null && point.step === selectedStep ? 13 : 8,
        })),
      },
    ],
  };
}
// Axis-less step chart of one metric for the overview. Same categories, step line and null gaps
// as stateChartOption; the selected step is a vertical line.
export function miniChartOption(
  data: Points,
  metric: Metric,
  selectedStep?: number,
  t: Theme = theme(),
) {
  const categories = categoriesOf(data);
  const marked = selectedStep == null ? -1 : data.findIndex((point) => point.step === selectedStep);
  return {
    animation: false,
    grid: { left: 6, right: 6, top: 6, bottom: 4 },
    xAxis: { type: 'category' as const, data: categories, boundaryGap: false, show: false },
    yAxis: { type: 'value' as const, min: 0, show: false },
    series: [
      {
        type: 'line' as const,
        name: metrics[metric][1],
        step: 'end' as const,
        connectNulls: false,
        showSymbol: true,
        symbolSize: 4,
        itemStyle: { color: t.state },
        lineStyle: { width: 1.5 },
        data: data.map((point, index) => ({
          value: [categories[index], point.v],
          step: point.step,
        })),
        markLine:
          marked < 0
            ? undefined
            : {
                silent: true,
                symbol: 'none',
                label: { show: false },
                lineStyle: { color: t.accent, width: 1, type: 'solid' as const },
                data: [{ xAxis: categories[marked] }],
              },
      },
    ],
  };
}
const shown = (v: number | null | undefined) => (v == null ? '未知' : String(+v.toFixed(3)));
export function StateChart({ events }: { events: Event[] }) {
  const { cases, rows } = useMemo(() => model(events), [events]);
  // null: the small-multiples overview; otherwise the detail view of that metric
  const [metric, setMetric] = useState<Metric | null>(null);
  const [caseId, setCase] = useState('');
  const { span, set, wide } = useUI();
  const selected = rows.find((x) => x.span.id === span)?.span;
  const parent = rows.find((x) => x.span.id === selected?.parent_span_id)?.span;
  const c =
    cases.find((x) => x.case_id === (parent?.data?.case_id ?? selected?.data?.case_id ?? caseId)) ??
    cases[0];
  if (!c)
    return (
      <Empty icon="state" title="等待案例状态">
        案例数据拉取后将显示每一步的状态变化。未知值不会补为零。
      </Empty>
    );
  const step = typeof selected?.data?.step === 'number' ? selected.data.step : undefined;
  const at = (d: Points) => d.find((x) => x.step === selected?.data?.step) ?? d.at(-1);
  const data = metric ? points(c, metric) : [];
  const current = at(data);
  const jump = (step: number | null) => {
    const parent = rows.find((x) => x.span.data?.case_id === c.case_id);
    const row = rows.find(
      (x) => x.span.parent_span_id === parent?.span.id && x.span.data?.step === step,
    );
    if (row) set({ span: row.span.id });
  };
  return (
    <div className="analysis-content">
      <div className="section-heading">
        <div>
          <span className="eyebrow">STATE VECTOR</span>
          <h3>状态向量阶梯图</h3>
        </div>
        <span className="count">{c.trace.length} 步</span>
      </div>
      {cases.length > 1 && (
        <select
          aria-label="案例"
          value={c.case_id}
          onChange={(e) => {
            set({ span: '' });
            setCase(e.target.value);
          }}
        >
          {cases.map((c) => (
            <option key={c.case_id}>{c.case_id}</option>
          ))}
        </select>
      )}
      {metric == null ? (
        <div className={`state-groups ${wide ? 'wide' : ''}`}>
          {metricGroups.map((g) => (
            <section key={g.title} className="detail-card state-group" aria-label={g.title}>
              <h4>{g.title}</h4>
              {g.metrics.map((k) => {
                const d = points(c, k);
                const last = at(d);
                return (
                  <div
                    key={k}
                    role="button"
                    tabIndex={0}
                    className="mini"
                    title={hover(k)}
                    aria-label={`${metrics[k][1]}（${k}）：${shown(last?.v)}，查看阶梯图`}
                    onClick={() => setMetric(k)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        setMetric(k);
                      }
                    }}
                  >
                    <div className="mini-head">
                      <b>{k}</b>
                      <span>{metrics[k][1]}</span>
                      <em className={last && last.v != null ? '' : 'unknown'}>
                        {last ? shown(last.v) : '—'}
                      </em>
                    </div>
                    <div className="mini-chart">
                      <Chart
                        label={metrics[k][1] + '缩略阶梯图'}
                        height={64}
                        option={miniChartOption(d, k, step)}
                      />
                    </div>
                  </div>
                );
              })}
            </section>
          ))}
        </div>
      ) : (
        <>
          <button className="text-button" onClick={() => setMetric(null)}>
            返回总览
          </button>
          <div className="metrics">
            {metricKeys.map((k) => (
              <button
                key={k}
                className={k === metric ? 'selected' : ''}
                title={hover(k)}
                onClick={() => setMetric(k)}
              >
                {k}
              </button>
            ))}
          </div>
          <div className="detail-card state-card">
            <b title={hover(metric)}>{metrics[metric][1]}</b>
            <Chart
              label={metrics[metric][1] + '阶梯图'}
              height={220}
              option={stateChartOption(data, metric, step)}
              onClick={(d) => {
                if (d && typeof d === 'object' && 'step' in d) jump(d.step as number | null);
              }}
            />
            <div className="state-points">
              {data.map((x) => (
                <button
                  key={x.step ?? 'start'}
                  title={x.v == null ? '未知' : String(x.v)}
                  className={`${x.v == null ? 'unknown' : ''} ${x === current ? 'chosen' : ''}`}
                  disabled={x.step == null}
                  onClick={() => jump(x.step)}
                >
                  {x.step ?? '初始'} · {x.v ?? '未知'}
                </button>
              ))}
            </div>
          </div>
          {metric === 'D_c' && current && (
            <div className="detail-card">
              <strong>按论断分解 · {current.step == null ? '初始' : `步骤 ${current.step}`}</strong>
              {Object.entries(current.state.claim_debt_breakdown ?? {}).map(([id, d]) => (
                <details key={id}>
                  <summary>
                    {id} · {d.debt ?? '未知'}
                  </summary>
                  <div className="detail-meta">
                    E {d.evidence_gap ?? '未知'} · V {d.verification_gap ?? '未知'} · K{' '}
                    {d.condition_gap ?? '未知'} · X {d.conflict_gap ?? '未知'}
                  </div>
                </details>
              ))}
            </div>
          )}
        </>
      )}
      {selected?.kind === 'step' && (
        <button className="text-button" onClick={() => set({ tab: 'trace' })}>
          定位到瀑布图 <Icon name="arrow" size={14} />
        </button>
      )}
    </div>
  );
}
