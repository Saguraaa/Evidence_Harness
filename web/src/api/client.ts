import type { components } from './schema';
type S = components['schemas'];
export type { S };
export async function request<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(
    `/api${path}`,
    body === undefined
      ? undefined
      : {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        },
  );
  const data = await res.json();
  if (!res.ok)
    throw new Error(
      data.message ?? (typeof data.detail === 'string' ? data.detail : `请求失败（${res.status}）`),
    );
  return data as T;
}
export const api = {
  mode: () => request<'fake' | 'live'>('/mode'),
  workspaces: () => request<S['Workspace'][]>('/workspaces'),
  pick: () => request<S['Workspace'] | null>('/workspaces/pick', {}),
  conversations: (task: string) =>
    request<S['Conversation'][]>(`/workspaces/${task}/conversations`),
  create: (task: string, title: string) =>
    request<S['Conversation']>(`/workspaces/${task}/conversations`, { title }),
  view: (cv: string) => request<S['ConversationView']>(`/conversations/${cv}`),
  send: (cv: string, query: string) => request<S['Run']>(`/conversations/${cv}/runs`, { query }),
  stop: (id: string) => request<S['Run']>(`/runs/${id}/stop`, {}),
  run: (id: string) => request<S['Run']>(`/runs/${id}`),
  resume: (id: string, body: S['ResumeRequest']) => request<S['Run']>(`/runs/${id}/resume`, body),
  snapshot: (id: string) => request<S['Graph']>(`/runs/${id}/graph`),
  graph: (id: string) => request<S['Graph']>(`/workspaces/${id}/graph`),
  equivalent: (id: string, body: S['Equivalence']) =>
    request<S['Graph']>(`/workspaces/${id}/graph/equivalence`, body),
  detail: (id: string, full: boolean) => request<S['Event']>(`/events/${id}?full=${full}`),
  perf: (group: string) => request<S['PerfRow'][]>(`/perf?group=${group}`),
};
