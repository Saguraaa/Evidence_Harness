import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type S } from '../../api/client';
import { Empty, Icon, Status } from '../../components';
import { useUI } from '../../ui';
import { ask, badge, delta, model, type Ask as AskPacket, type Event } from '../analysis/model';

export function useView() {
  const cv = useUI((s) => s.cv);
  return useQuery({ queryKey: ['conversation', cv], queryFn: () => api.view(cv), enabled: !!cv });
}
const prompts = [
  ['paper_applicability', '论文适用性', '这篇论文的方法适用于我的小样本数据集吗？'],
  ['reproduction_priority', '复现优先级', '比较这些论文的复现优先级，考虑预算与硬件限制。'],
  ['technical_review', '技术评审', '请评审该方法在低数据场景中的性能提升主张。'],
  ['paper_conflict', '论文冲突', '两篇论文给出了相反结论，哪些实验条件可以解释冲突？'],
];
function Inline({ value }: { value: string }) {
  return (
    <>
      {value
        .split(/(\*\*.+?\*\*|`[^`]+`)/g)
        .map((s, i) =>
          s.startsWith('**') && s.endsWith('**') ? (
            <strong key={i}>{s.slice(2, -2)}</strong>
          ) : s.startsWith('`') && s.endsWith('`') ? (
            <code key={i}>{s.slice(1, -1)}</code>
          ) : (
            s
          ),
        )}
    </>
  );
}
function Answer({ content }: { content: string }) {
  const blocks = content.trim().split(/\n\s*\n/);
  return (
    <div className="answer-content">
      {blocks.map((b, i) => (
        <div key={i}>
          {b.split('\n').map((line, j) =>
            line.startsWith('### ') ? (
              <h3 key={j}>{line.slice(4)}</h3>
            ) : line.startsWith('- ') ? (
              <div className="bullet" key={j}>
                <i />
                <span>
                  <Inline value={line.slice(2)} />
                </span>
              </div>
            ) : (
              <p key={j}>
                <Inline value={line} />
              </p>
            ),
          )}
        </div>
      ))}
    </div>
  );
}
const ALLOW = /允许|同意|批准|allow|approve/i;
const DENY = /拒绝|不允许|不同意|deny|reject/i;
type Reply = Pick<S['ResumeRequest'], 'status' | 'answers'>;
function Approval({
  packet,
  send,
  busy,
}: {
  packet: AskPacket;
  send: (reply: Reply) => void;
  busy: boolean;
}) {
  const [first] = packet.questions;
  const labels = first.options.map((o) => o.label);
  const allow = labels.find((l) => ALLOW.test(l));
  const deny = labels.find((l) => DENY.test(l));
  return (
    <div className="ask detail-card approval">
      <strong>{first.header || '需要你的确认'}</strong>
      <p>{first.question}</p>
      <div className="actions">
        <button
          type="button"
          className="primary"
          disabled={busy}
          onClick={() =>
            send({ status: 'answered', answers: [{ selected_options: allow ? [allow] : [] }] })
          }
        >
          允许
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            send(
              deny
                ? { status: 'answered', answers: [{ selected_options: [deny] }] }
                : { status: 'skipped', answers: [] },
            )
          }
        >
          拒绝
        </button>
      </div>
    </div>
  );
}
function Ask({ event, run }: { event: Event; run: S['Run'] }) {
  const packet = ask(event);
  const [picked, pick] = useState<string[][]>(() => packet.questions.map(() => []));
  const [typed, type] = useState<string[]>(() => packet.questions.map(() => ''));
  const [problem, fail] = useState('');
  const resume = useMutation({
    mutationFn: (reply: Reply) =>
      api.resume(run.run_id, {
        contract_version: '1.0',
        request_id: packet.request_id,
        source: packet.source,
        ...reply,
      }),
  });
  const send = (reply: Reply) => resume.mutate(reply);
  const busy = resume.isPending || resume.isSuccess;
  const labels = packet.questions[0].options.map((o) => o.label);
  const approval =
    packet.source !== 'ask_user_interrupt' &&
    packet.questions.length === 1 &&
    (!labels.length || (labels.some((l) => ALLOW.test(l)) && labels.some((l) => DENY.test(l))));
  if (approval) return <Approval packet={packet} send={send} busy={busy} />;
  const choose = (i: number, label: string, multi: boolean, on: boolean) =>
    pick(
      picked.map((chosen, j) =>
        j !== i
          ? chosen
          : multi
            ? on
              ? [...chosen, label]
              : chosen.filter((x) => x !== label)
            : [label],
      ),
    );
  const write = (i: number, value: string) => type(typed.map((v, j) => (j === i ? value : v)));
  return (
    <form
      className="ask detail-card"
      onSubmit={(e) => {
        e.preventDefault();
        if (packet.questions.some((_, i) => !picked[i].length && !typed[i].trim())) {
          fail('请回答每个问题，或选择「跳过」。');
          return;
        }
        fail('');
        send({
          status: 'answered',
          answers: packet.questions.map((_, i) => ({
            selected_options: picked[i],
            ...(typed[i].trim() ? { custom_input: typed[i].trim() } : {}),
          })),
        });
      }}
    >
      <strong>Agent01 需要你补充信息</strong>
      {packet.questions.map((q, i) => (
        <fieldset key={i}>
          <legend>
            {q.header && <span className="muted">{q.header} · </span>}
            {q.question}
          </legend>
          {q.options.map((o) => (
            <label key={o.label} title={o.description}>
              <input
                type={q.multi_select ? 'checkbox' : 'radio'}
                name={`q${i}`}
                checked={picked[i].includes(o.label)}
                onChange={(e) => choose(i, o.label, q.multi_select, e.target.checked)}
              />
              {o.label}
              {o.description && <span className="muted"> · {o.description}</span>}
            </label>
          ))}
          {q.options.length ? (
            <textarea
              rows={1}
              aria-label={`补充说明 ${i + 1}`}
              placeholder="补充说明（可选）"
              onChange={(e) => write(i, e.target.value)}
            />
          ) : (
            <input
              aria-label={q.question}
              placeholder="请输入回答"
              onChange={(e) => write(i, e.target.value)}
            />
          )}
        </fieldset>
      ))}
      <div className="actions">
        <button className="primary" disabled={busy}>
          发送补充信息 <Icon name="send" size={15} />
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => send({ status: 'skipped', answers: [] })}
        >
          跳过
        </button>
      </div>
      {(problem || resume.error) && <p className="error">{problem || resume.error?.message}</p>}
    </form>
  );
}
export function Chat() {
  const ui = useUI();
  const cache = useQueryClient();
  const view = useView();
  const [draft, setDraft] = useState('');
  const input = useRef<HTMLTextAreaElement>(null);
  const feed = useRef<HTMLElement>(null);
  const { data: ws = [] } = useQuery({ queryKey: ['workspaces'], queryFn: api.workspaces });
  const { data: cvs = [] } = useQuery({
    queryKey: ['conversations', ui.task],
    queryFn: () => api.conversations(ui.task),
    enabled: !!ui.task,
  });
  const runs = view.data?.runs ?? [];
  const newest = runs.at(-1);
  const active = runs.find((r) => r.status === 'running' || r.status === 'waiting');
  const messages = view.data?.messages ?? [];
  const events = view.data?.events ?? [];
  const byRun = useMemo(() => {
    const map = new Map<string, Event[]>();
    for (const e of events) map.set(e.run_id, [...(map.get(e.run_id) ?? []), e]);
    return map;
  }, [events]);
  const send = useMutation({
    mutationFn: (value: string) => api.send(ui.cv, value),
    onSuccess: (r) => {
      setDraft('');
      ui.set({ run: r.run_id, span: '' });
      return cache.invalidateQueries({ queryKey: ['conversation', r.conversation_id] });
    },
  });
  const stop = useMutation({
    mutationFn: (id: string) => api.stop(id),
    onSuccess: (r) => cache.invalidateQueries({ queryKey: ['conversation', r.conversation_id] }),
  });
  useEffect(() => {
    setDraft('');
  }, [ui.cv]);
  useEffect(() => {
    const el = feed.current;
    if (!el) return;
    if (el.scrollHeight - el.scrollTop - el.clientHeight < 460) el.scrollTop = el.scrollHeight;
  }, [messages.length, events.length]);
  const task = ws.find((w) => w.task_id === ui.task);
  const cv = cvs.find((c) => c.id === ui.cv);
  const current = ui.run || newest?.run_id || '';
  const submit = () => {
    if (draft.trim() && !active && !send.isPending && ui.cv) send.mutate(draft.trim());
  };
  return (
    <main className="chat-column">
      <header className="main-header">
        <div className="breadcrumbs">
          <Icon name="folder" size={16} />
          <span>{task?.label ?? '工作区'}</span>
          <Icon name="chevron" size={12} />
          <b>{cv?.title ?? '研究对话'}</b>
        </div>
        <button
          className="icon-button panel-button"
          title="切换运行分析"
          aria-label="切换运行分析"
          onClick={() => ui.panel(current, !(ui.panels[current] ?? !current))}
        >
          <Icon name="panel" />
        </button>
      </header>
      <section className="chat-feed" ref={feed} aria-label="研究对话内容">
        <div className="chat-width">
          <div className="chat-intro">
            <div className="eyebrow">
              <span className="little-rule" /> RESEARCH WORKBENCH
            </div>
            <h1>{cv?.title ?? '研究对话'}</h1>
            <p>提出科研问题，沿着执行步骤追溯判断依据。</p>
          </div>
          {view.error && <div className="banner error">{view.error.message}</div>}
          {!ui.cv ? (
            <Empty icon="chat" title={ui.task ? '选择或新建一条对话' : '打开一个本地工作区'}>
              {ui.task
                ? '从左侧开始，问题和回答会保存在这个工作区。'
                : '点击左侧「＋」选择目录，开启一条研究对话。'}
            </Empty>
          ) : null}
          {ui.cv && !messages.length && !view.isPending && (
            <div className="starter">
              <div className="eyebrow">四类研究场景</div>
              <div className="starter-grid">
                {prompts.map(([id, title, q]) => (
                  <button
                    key={id}
                    onClick={() => {
                      setDraft(q + (id !== 'paper_applicability' ? ` #scenario=${id}` : ''));
                      input.current?.focus();
                    }}
                  >
                    <Icon name="book" />
                    <strong>{title}</strong>
                    <span>{q}</span>
                    <Icon name="arrow" size={14} />
                  </button>
                ))}
              </div>
            </div>
          )}
          {runs.map((r) => {
            const history = byRun.get(r.run_id) ?? [];
            const ms = messages.filter((m) => m.run_id === r.run_id);
            const user = ms.find((m) => m.role === 'user');
            const assistant = ms.find((m) => m.role === 'assistant');
            const waiting =
              r.status === 'waiting'
                ? history.filter((e) => e.type === 'chat.ask_user_question').at(-1)
                : undefined;
            const pending = history
              .filter((e) => e.type === 'chat.delta')
              .map(delta)
              .join('');
            const caseBadge = badge(history);
            const acquired = model(history).rows.find((x) => x.span.kind === 'case');
            const unreachable = history.filter((e) => e.type === 'case.unreachable');
            return (
              <article key={r.run_id} className="round">
                {user && (
                  <div className="user-message">
                    <span>你 · 研究者</span>
                    <div>{user.content}</div>
                  </div>
                )}
                <div className="assistant">
                  <div className="assistant-identity">
                    <span className="agent-avatar">
                      <Icon name="logo" size={17} />
                    </span>
                    <b>Agent01</b>
                    <span className="agent-sub">研究协调员</span>
                    <Status status={r.status} />
                  </div>
                  {assistant ? (
                    <Answer content={assistant.content} />
                  ) : pending ? (
                    <Answer content={pending} />
                  ) : r.status === 'running' ? (
                    <p className="streaming">正在处理研究问题…</p>
                  ) : null}
                  {waiting && <Ask key={waiting.id} run={r} event={waiting} />}
                  {r.status === 'interrupted' && (
                    <div className="banner">
                      {r.interrupted_reason === 'user'
                        ? '已停止本地接收；平台端未发送中断指令。'
                        : '本轮在服务停止时中断。'}
                    </div>
                  )}
                  {r.status === 'error' && (
                    <div className="banner error" role="alert">
                      {r.interrupted_reason ?? '运行失败'}
                    </div>
                  )}
                  {unreachable.map((e) => (
                    <div key={e.id} className="banner error">
                      案例数据不可达：{String(e.data?.case_id)} · {String(e.data?.message ?? '')}
                    </div>
                  ))}
                  <div className="answer-footer">
                    <button
                      className="evidence-button"
                      onClick={() => ui.focus(r.run_id, acquired?.span.id)}
                    >
                      <Icon name="graph" size={16} /> 依据{' '}
                      {caseBadge && <span className="evidence-badge">{caseBadge}</span>}
                      <Icon name="chevron" size={13} />
                    </button>
                    <span className="mono">
                      {acquired?.span.kind === 'case' && acquired.span.status === 'ok'
                        ? acquired.span.label
                        : r.request_id
                          ? `请求 ${r.request_id.slice(0, 8)}`
                          : ''}
                    </span>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      </section>
      <div className="composer-wrap">
        <div className="composer chat-width">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              submit();
            }}
          >
            <textarea
              ref={input}
              rows={2}
              aria-label="研究问题"
              disabled={!ui.cv}
              value={draft}
              placeholder={ui.cv ? '输入研究问题…' : '先在左侧选择一条对话'}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  submit();
                }
              }}
            />
            <div>
              <span>
                <i /> Agent01 <span className="muted">· 当前工作区</span>
              </span>
              {active ? (
                <button
                  type="button"
                  className="primary stop-button"
                  disabled={stop.isPending}
                  onClick={() => stop.mutate(active.run_id)}
                >
                  <Icon name="stop" size={16} /> 停止
                </button>
              ) : (
                <button className="primary" disabled={!ui.cv || !draft.trim() || send.isPending}>
                  发送 <Icon name="send" size={16} />
                </button>
              )}
            </div>
          </form>
          {(send.error || stop.error) && (
            <p className="error" role="alert">
              {(send.error || stop.error)?.message}
            </p>
          )}
          <div className="composer-note">
            <span>Enter 发送 · Shift + Enter 换行</span>
            <span>
              <Icon name="info" size={13} /> 证据判断仍需人工核查
            </span>
          </div>
        </div>
      </div>
    </main>
  );
}
