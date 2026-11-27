import { useEffect } from 'react';
import { Icon, Status } from '../../components';
import { useUI, type Tab } from '../../ui';
import { autoEvents } from '../../api/stream';
import { useView } from '../chat/Chat';
import { badge } from './model';
import { Trace } from './trace/Trace';
import { StateChart } from './state/State';
import { GraphView } from './graph/Graph';
const tabs: [Tab, string, string][] = [
  ['trace', '调用轨迹', 'trace'],
  ['state', '状态向量', 'state'],
  ['graph', '资料图谱', 'graph'],
];
export function Analysis() {
  const ui = useUI();
  const view = useView();
  const runs = view.data?.runs ?? [];
  const selected = runs.find((r) => r.run_id === ui.run) ?? runs.at(-1);
  const run = selected?.run_id ?? '';
  const events = view.data?.events.filter((e) => e.run_id === run) ?? [];
  useEffect(() => {
    if (run && ui.run !== run) ui.set({ run });
  }, [run, ui.run, ui.set]);
  const auto = events.some((e) => autoEvents.has(e.type));
  useEffect(() => {
    if (auto && run) ui.auto(run);
  }, [auto, run, ui.auto]);
  const opened = ui.panels[run] ?? !run;
  const evidence = badge(events);
  if (!opened)
    return (
      <aside className="analysis-rail">
        <button
          className="icon-button"
          aria-label="展开分析区"
          onClick={() => ui.panel(run, true)}
          title="展开分析区"
        >
          <Icon name="panel" />
        </button>
        {selected && <span title={selected.status} className={`rail-status ${selected.status}`} />}
        <button className="rail-title" onClick={() => ui.panel(run, true)}>
          运行分析 {evidence && `· ${evidence}`}
        </button>
      </aside>
    );
  return (
    <aside className={`analysis ${ui.wide ? 'wide' : ''}`}>
      <header className="analysis-header">
        <div className="analysis-mark">
          <Icon name="trace" size={20} />
        </div>
        <div>
          <h2>运行分析</h2>
          <small>OBSERVABILITY</small>
        </div>
        <Status status={selected?.status} />
        <button
          className="icon-button"
          title={ui.wide ? '还原宽度' : '放宽分析区'}
          aria-label={ui.wide ? '还原宽度' : '放宽分析区'}
          aria-pressed={ui.wide}
          onClick={() => ui.setWide(!ui.wide)}
        >
          <Icon name={ui.wide ? 'shrink' : 'expand'} size={19} />
        </button>
        <button
          className="icon-button"
          title="收起分析区"
          aria-label="收起分析区"
          onClick={() => ui.panel(run, false)}
        >
          <Icon name="panel" size={19} />
        </button>
      </header>
      <div className="analysis-tabs" role="tablist" aria-label="分析视图">
        {tabs.map(([id, name, icon]) => (
          <button
            key={id}
            role="tab"
            aria-selected={ui.tab === id}
            className={ui.tab === id ? 'active' : ''}
            onClick={() => ui.set({ tab: id })}
          >
            <Icon name={icon} size={15} />
            {name}
            {id === 'graph' && evidence && (
              <span className="tab-badge" title={evidence}>
                {evidence}
              </span>
            )}
          </button>
        ))}
      </div>
      <div className="analysis-scroll" role="tabpanel">
        {ui.tab === 'trace' ? (
          <Trace events={events} />
        ) : ui.tab === 'state' ? (
          <StateChart key={run} events={events} />
        ) : (
          <GraphView key={run} />
        )}
      </div>
      <footer className="analysis-footer">
        <span>
          <i /> 本地事件流
        </span>
        <span
          title={[selected?.agentarts_session_id, selected?.request_id, selected?.user_id]
            .filter(Boolean)
            .join('\n')}
        >
          {run ? run.slice(0, 14) + '…' : '等待运行'}
        </span>
      </footer>
    </aside>
  );
}
