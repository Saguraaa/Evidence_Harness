import { describe, expect, it } from 'vitest';
import type { S } from '../../../api/client';
import { theme } from '../../../theme';
import {
  metricGroups,
  metricKeys,
  metrics,
  miniChartOption,
  points,
  stateChartOption,
} from './State';

const vector = (match: number | null): S['StateVector'] => ({
  contract_version: '1.0',
  claim_evidence_debt: {},
  claim_debt_breakdown: {},
  condition_match: match,
});
const step = (n: number, ms: number, match: number | null): S['CaseSnapshot']['trace'][number] => ({
  contract_version: '1.0',
  step: n,
  timestamp: new Date(Date.UTC(2026, 10, 25, 0, 0, 0, ms)).toISOString(),
  latency_ms: 1,
  action: 'VERIFY_EVIDENCE',
  reason: '',
  success: true,
  summary: '',
  state_before: vector(null),
  state_after: vector(match),
  details: {},
});
const snapshot: S['CaseSnapshot'] = {
  contract_version: '1.0',
  case_id: 'ER-123456789A',
  scenario: 'technical_review',
  claims: [],
  evidence: [],
  conflicts: [],
  evidence_ids_used: [],
  budget: {},
  state: vector(0.4),
  trace: [step(1, 100, null), step(2, 200, 0), step(3, 300, 0.4)],
};
const data = points(snapshot, 'M');

describe('state small multiples', () => {
  it('groups cover the 14 metrics exactly once', () => {
    const flat = metricGroups.flatMap((g) => g.metrics);
    expect(metricGroups).toHaveLength(4);
    expect(flat).toHaveLength(14);
    expect(new Set(flat).size).toBe(14);
    expect([...flat].sort()).toEqual([...metricKeys].sort());
  });
  it('uses the same categories as the big chart', () => {
    const mini = miniChartOption(data, 'M', 2);
    expect(mini.xAxis.data).toEqual(['初始', '1', '2', '3']);
    expect(mini.xAxis.data).toEqual(stateChartOption(data, 'M', 2).xAxis.data);
  });
  it('keeps null values as gaps instead of filling zero', () => {
    const [series] = miniChartOption(data, 'M').series;
    expect(series.data.map((p) => p.value)).toEqual([
      ['初始', null],
      ['1', null],
      ['2', 0],
      ['3', 0.4],
    ]);
    expect(series).toMatchObject({ step: 'end', connectNulls: false });
  });
  it('marks the selected step with a vertical line and nothing otherwise', () => {
    const t = theme((name) => (name === '--c-accent' ? 'rgb(1, 2, 3)' : ''));
    const [marked] = miniChartOption(data, 'M', 2, t).series;
    expect(marked.markLine?.data).toEqual([{ xAxis: '2' }]);
    expect(marked.markLine?.lineStyle.color).toBe('rgb(1, 2, 3)');
    expect(miniChartOption(data, 'M').series[0].markLine).toBeUndefined();
    expect(miniChartOption(data, 'M', 9).series[0].markLine).toBeUndefined();
  });
  it('names D_c as the maximum claim debt', () => {
    expect(metrics.D_c[1]).toBe('最大论断债务');
  });
});
