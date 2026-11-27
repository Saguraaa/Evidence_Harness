import { useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import type { S } from './client';
import { useUI } from '../ui';
export const autoEvents = new Set([
  'chat.tool_call',
  'chat.tool_update',
  'chat.tool_result',
  'case.detected',
]);
export function useStream() {
  const cache = useQueryClient();
  useEffect(() => {
    const es = new EventSource('/api/stream');
    const onEvent = (msg: MessageEvent<string>) => {
      const ev = JSON.parse(msg.data) as S['Event'];
      const ui = useUI.getState();
      if (autoEvents.has(ev.type) && ui.cv === ev.conversation_id) ui.auto(ev.run_id);
      cache.setQueryData<S['ConversationView']>(['conversation', ev.conversation_id], (view) => {
        if (!view || view.events.some((old) => old.id === ev.id)) return view;
        return { ...view, events: [...view.events, ev] };
      });
      if (
        [
          'run.started',
          'run.finished',
          'run.interrupted',
          'run.answered',
          'chat.ask_user_question',
          'session.rotated',
        ].includes(ev.type)
      ) {
        void cache.invalidateQueries({ queryKey: ['conversation', ev.conversation_id] });
        void cache.invalidateQueries({ queryKey: ['conversations', ev.task_id] });
      }
      if (ev.type === 'case.fetched' || ev.type === 'graph.equivalence') {
        void cache.invalidateQueries({ queryKey: ['graph'] });
        void cache.invalidateQueries({ queryKey: ['perf'] });
      }
      if (['chat.tool_result', 'chat.usage_metadata', 'run.finished'].includes(ev.type))
        void cache.invalidateQueries({ queryKey: ['perf'] });
    };
    es.addEventListener('update', onEvent);
    return () => {
      es.close();
    };
  }, [cache]);
}
