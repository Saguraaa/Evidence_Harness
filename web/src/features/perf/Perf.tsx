import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../../api/client';
import { Empty, Icon } from '../../components';
import { useUI } from '../../ui';
import { duration } from '../analysis/model';
const groups = [
  ['agent', '按 Agent'],
  ['action', '按动作'],
  ['scenario', '按场景'],
];
export function Perf() {
  const [group, setGroup] = useState('agent');
  const [expanded, setExpanded] = useState('');
  const [error, setError] = useState('');
  const ui = useUI();
  const workspaces = useQuery({ queryKey: ['workspaces'], queryFn: api.workspaces });
  const q = useQuery({ queryKey: ['perf', group], queryFn: () => api.perf(group) });
  const data = q.data ?? [];
  const open = async (id: string) => {
    try {
      const r = await api.run(id);
      for (const w of workspaces.data ?? []) {
        const list = await api.conversations(w.task_id);
        if (list.some((c) => c.id === r.conversation_id)) {
          ui.select(w.task_id, r.conversation_id, id);
          ui.focus(id);
          return;
        }
      }
      setError('没有找到该运行的工作区。');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  const total = data.reduce((n, row) => n + row.count, 0);
  const failures = data.reduce((n, row) => n + row.count * row.failure_rate, 0);
  return (
    <main className="perf">
      <header className="main-header">
        <div className="breadcrumbs">
          <Icon name="chart" /> 工作台 <Icon name="chevron" size={12} /> <b>性能概览</b>
        </div>
      </header>
      <div className="perf-body">
        <span className="eyebrow">EXECUTION PERFORMANCE</span>
        <h1>性能概览</h1>
        <p className="muted">从本地运行事件汇总耗时、失败率与调用量。</p>
        <div className="stats">
          <div>
            <span>已结束调用</span>
            <strong>{total}</strong>
          </div>
          <div>
            <span>失败率</span>
            <strong>
              {total ? ((failures / total) * 100).toFixed(1) : '0.0'}
              <small>%</small>
            </strong>
          </div>
          <div>
            <span>当前分组数</span>
            <strong>{data.length}</strong>
          </div>
        </div>
        <div className="segmented perf-segment">
          {groups.map(([id, label]) => (
            <button
              key={id}
              className={group === id ? 'active' : ''}
              onClick={() => {
                setExpanded('');
                setGroup(id);
              }}
            >
              {label}
            </button>
          ))}
        </div>
        {(error || q.error) && (
          <p className="error" role="alert">
            {error || q.error?.message}
          </p>
        )}
        {data.length ? (
          <div className="perf-table">
            <table>
              <thead>
                <tr>
                  <th>分组</th>
                  <th>调用量</th>
                  <th>失败率</th>
                  <th>P50</th>
                  <th>P90</th>
                  <th>P99</th>
                </tr>
              </thead>
              <tbody>
                {data.map((row) => (
                  <tr key={row.group}>
                    <th>
                      <button
                        className="text-button"
                        onClick={() => setExpanded(expanded === row.group ? '' : row.group)}
                      >
                        {row.group}{' '}
                        <Icon name={expanded === row.group ? 'down' : 'chevron'} size={13} />
                      </button>
                      {expanded === row.group && (
                        <div className="perf-runs">
                          {row.runs.map((id) => (
                            <button
                              key={id}
                              className="text-button mono"
                              onClick={() => void open(id)}
                            >
                              {id} <Icon name="arrow" size={13} />
                            </button>
                          ))}
                        </div>
                      )}
                    </th>
                    <td>{row.count}</td>
                    <td>{(row.failure_rate * 100).toFixed(1)}%</td>
                    <td>{duration(row.p50)}</td>
                    <td>{duration(row.p90)}</td>
                    <td>{duration(row.p99)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty icon="chart" title={q.isPending ? '读取性能数据…' : '暂无调用统计'}>
            完成一轮工具调用后，统计将自动更新。
          </Empty>
        )}
      </div>
    </main>
  );
}
