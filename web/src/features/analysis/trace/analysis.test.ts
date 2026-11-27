import { describe, expect, it, vi } from 'vitest';
import { ask, badge, delta, model } from '../model';
import { waterfall } from '../trace/Trace';
import { points, stateChartOption } from '../state/State';
import { elements } from '../graph/Graph';
import type { S } from '../../../api/client';

const stamp = '2026-11-25T00:00:00.100Z';
const before: S['StateVector'] = {
  contract_version: '1.0',
  claim_evidence_debt: {},
  claim_debt_breakdown: {},
  condition_match: null,
};
const after = { ...before, condition_match: 0.4 };
const snapshot: S['CaseSnapshot'] = {
  contract_version: '1.0',
  case_id: 'ER-123456789A',
  scenario: 'technical_review',
  claims: [],
  evidence: [],
  conflicts: [],
  evidence_ids_used: [],
  budget: {},
  state: after,
  trace: [
    {
      contract_version: '1.0',
      step: 1,
      timestamp: stamp,
      latency_ms: 100,
      action: 'VERIFY_EVIDENCE',
      reason: '验证来源',
      success: true,
      summary: '',
      state_before: before,
      state_after: after,
      details: {},
    },
  ],
};
const base = Date.parse(stamp) - 100;
const root: S['Span'] = {
  contract_version: '1.0',
  id: 'sp_root',
  kind: 'run',
  label: 'Run',
  relation: 'observed',
  started_at: base,
  ended_at: base + 200,
  status: 'ok',
  data: {},
};
const step: S['Span'] = {
  ...root,
  id: 'sp_step',
  kind: 'step',
  parent_span_id: 'sp_root',
  label: 'VERIFY_EVIDENCE',
  ended_at: base + 100,
  data: { step: 1 },
};
const event = (type: S['EventType'], data: S['Event']['data']): S['Event'] => ({
  contract_version: '1.0',
  id: type,
  created_at: stamp,
  timestamp_ms: base,
  task_id: 'ws_1',
  conversation_id: 'cv_1',
  run_id: 'run_1',
  source: 'local',
  type,
  relation: 'observed',
  data,
});

describe('analysis data series', () => {
  it('lays out the run and one step with unknown queue time', () => {
    const rows = model([
      event('run.started', { span: root }),
      event('case.fetched', { snapshot, steps: [step] }),
    ]).rows;
    expect(rows.map((r) => r.depth)).toEqual([0, 1]);
    expect(waterfall(rows, base + 200)).toEqual([
      [0, 0, 200, -1],
      [1, 0, 100, -1],
    ]);
  });
  it('adds exactly one state point per step and preserves null gaps', () => {
    expect(points(snapshot, 'M').map((p) => [p.t, p.v, p.step])).toEqual([
      [0, null, null],
      [100, 0.4, 1],
    ]);
  });
  it('keeps each state on its own step even when two steps finish at the same time', () => {
    const [first] = snapshot.trace;
    const zero = { ...before, condition_match: 0 };
    const sameTime = {
      ...snapshot,
      trace: [
        { ...first, latency_ms: 1, state_after: before },
        { ...first, step: 2, timestamp: '2026-11-25T00:00:00.102Z', state_after: zero },
        { ...first, step: 3, timestamp: '2026-11-25T00:00:00.102Z', state_after: after },
      ],
    };
    const option = stateChartOption(points(sameTime, 'M'), 'M', 2);
    expect(option.xAxis.data).toEqual(['初始', '1', '2', '3']);
    expect(option.series[0].data.map((p) => [p.value, p.step, p.symbolSize])).toEqual([
      [['初始', null], null, 8],
      [['1', null], 1, 8],
      [['2', 0], 2, 13],
      [['3', 0.4], 3, 8],
    ]);
    expect(option.series[0]).toMatchObject({ step: 'end', connectNulls: false });
  });
  it('does not add graph edges beyond the ledger projection', () => {
    const g: S['Graph'] = {
      contract_version: '1.0',
      nodes: [
        { contract_version: '1.0', id: 'answer', kind: 'Answer', label: '回答', data: {} },
        { contract_version: '1.0', id: 'excerpt', kind: 'Excerpt', label: '片段', data: {} },
      ],
      edges: [{ contract_version: '1.0', kind: 'cites', source: 'answer', target: 'excerpt' }],
    };
    expect(elements(g).map((x) => x.data.id)).toEqual([
      'answer',
      'excerpt',
      'cites|answer|excerpt',
    ]);
  });
  it('shows zero evidence only after fetching and distinguishes unreachability', () => {
    expect(badge([event('case.detected', { case_id: snapshot.case_id })])).toBe('检索中');
    expect(badge([event('case.fetched', { snapshot })])).toBe('零命中');
    expect(badge([event('case.unreachable', { case_id: snapshot.case_id })])).toBe('不可达');
  });
  it('reads official InvokeChat payloads directly', () => {
    const chunk = event('chat.delta', {
      payload: { event_type: 'chat.delta', session_id: 's', request_id: 'r', content: '你好' },
    });
    expect(delta(chunk)).toBe('你好');
    const question = event('chat.ask_user_question', {
      payload: {
        event_type: 'chat.ask_user_question',
        request_id: 'r1',
        session_id: 's',
        source: 'permission_interrupt',
        questions: [
          {
            question: '是否允许？',
            header: '工具权限',
            multi_select: false,
            options: [{ label: '允许', description: '' }],
          },
        ],
      },
    });
    expect(ask(question)).toMatchObject({
      request_id: 'r1',
      source: 'permission_interrupt',
      questions: [{ multi_select: false, options: [{ label: '允许' }] }],
    });
  });
  it('keeps the clock correction on the step span data', () => {
    const shifted = { ...step, data: { step: 1, clock_offset_ms: -5000 } };
    const rows = model([
      event('run.started', { span: root }),
      event('case.fetched', { snapshot, steps: [shifted] }),
    ]).rows;
    expect(rows[1].span.data?.clock_offset_ms).toBe(-5000);
  });
  it('does not reopen a panel manually collapsed for the same run', async () => {
    vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => {} });
    const { useUI } = await import('../../../ui');
    useUI.getState().auto('run_1');
    expect(useUI.getState().panels.run_1).toBe(true);
    useUI.getState().panel('run_1', false);
    useUI.getState().auto('run_1');
    expect(useUI.getState().panels.run_1).toBe(false);
    useUI.getState().auto('run_2');
    expect(useUI.getState().panels.run_2).toBe(true);
    vi.unstubAllGlobals();
  });
});
