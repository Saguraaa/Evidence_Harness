import { useEffect } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../../api/client';
import { Icon, Status } from '../../components';
import { useUI } from '../../ui';

export function Sidebar() {
  const ui = useUI();
  const cache = useQueryClient();
  const { data: workspaces = [], error } = useQuery({
    queryKey: ['workspaces'],
    queryFn: api.workspaces,
  });
  const { data: items = [] } = useQuery({
    queryKey: ['conversations', ui.task],
    queryFn: () => api.conversations(ui.task),
    enabled: !!ui.task,
  });
  useEffect(() => {
    if (!ui.task && workspaces.length) ui.select(workspaces[0].task_id);
  }, [ui.task, ui.select, workspaces]);
  const mode = useQuery({ queryKey: ['mode'], queryFn: api.mode });
  const pick = useMutation({
    mutationFn: api.pick,
    onSuccess: async (w) => {
      await cache.invalidateQueries({ queryKey: ['workspaces'] });
      if (w) ui.select(w.task_id);
    },
  });
  const create = useMutation({
    mutationFn: () => api.create(ui.task, `新对话 ${items.length + 1}`),
    onSuccess: async (cv) => {
      await cache.invalidateQueries({ queryKey: ['conversations', cv.task_id] });
      ui.select(cv.task_id, cv.id);
    },
  });
  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-icon">
          <Icon name="logo" size={23} />
        </div>
        <div>
          <b>EvidenceRoute</b>
          <small>RESEARCH HARNESS</small>
        </div>
      </div>
      <div className="nav-label">
        工作台 <span>01</span>
      </div>
      <button
        className={`side-link ${ui.page === 'chat' ? 'active' : ''}`}
        onClick={() => ui.set({ page: 'chat' })}
      >
        <Icon name="chat" /> 研究对话 <Icon name="chevron" size={13} />
      </button>
      <button
        className={`side-link ${ui.page === 'perf' ? 'active' : ''}`}
        onClick={() => ui.set({ page: 'perf' })}
      >
        <Icon name="chart" /> 性能概览 <Icon name="chevron" size={13} />
      </button>
      <div className="nav-label workspace-label">
        工作区{' '}
        <button
          className="icon-button"
          aria-label="选择工作区目录"
          title="选择工作区目录"
          onClick={() => pick.mutate()}
          disabled={pick.isPending}
        >
          <Icon name="plus" size={17} />
        </button>
      </div>
      {!workspaces.length && (
        <button className="side-link" onClick={() => pick.mutate()} disabled={pick.isPending}>
          <Icon name="folder" />
          {pick.isPending ? '正在选择目录…' : '添加本地工作区'}
        </button>
      )}
      <div className="side-scroll">
        {workspaces.map((w) => (
          <div key={w.task_id}>
            <button
              className={`side-link workspace ${w.task_id === ui.task ? 'selected' : ''}`}
              onClick={() => ui.select(w.task_id, w.task_id === ui.task ? ui.cv : '')}
              title={w.path}
            >
              <Icon name="folder" />
              <span>{w.label}</span>
              <Icon name={w.task_id === ui.task ? 'down' : 'chevron'} size={13} />
            </button>
            {w.task_id === ui.task && (
              <div className="conversations">
                {items.map((cv) => (
                  <button
                    key={cv.id}
                    onClick={() => ui.select(w.task_id, cv.id)}
                    className={`conversation ${cv.id === ui.cv ? 'current' : ''}`}
                    title={cv.title}
                  >
                    <Icon name="chat" size={14} />
                    <span>{cv.title}</span>
                    {cv.status && <Status status={cv.status} />}
                  </button>
                ))}
                <button
                  className="new-chat"
                  disabled={create.isPending}
                  onClick={() => create.mutate()}
                >
                  <Icon name="plus" size={15} /> 新建对话
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
      {(error || pick.error || create.error) && (
        <p className="side-error" role="alert">
          {(error || pick.error || create.error)?.message}
        </p>
      )}
      <footer className="side-footer">
        <span className="mode-dot" />
        <div>
          <b>{mode.data === 'live' ? '云端连接' : '本地模拟'}</b>
          <small>{mode.data === 'live' ? 'AgentArts 已配置' : 'FAKE · 不连接云端'}</small>
        </div>
        <span className="version">MVP</span>
      </footer>
    </aside>
  );
}
