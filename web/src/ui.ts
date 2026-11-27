import { create } from 'zustand';
export type Tab = 'trace' | 'state' | 'graph';
export type TraceView = 'timeline' | 'graph';
const store = (key: string) => {
  try {
    return globalThis.localStorage?.getItem(key) ?? '';
  } catch {
    return '';
  }
};
const save = (key: string, value: string) => {
  try {
    globalThis.localStorage?.setItem(key, value);
  } catch {
    // storage unavailable: the choice just won't survive a reload
  }
};
interface UI {
  task: string;
  cv: string;
  run: string;
  span: string;
  page: 'chat' | 'perf';
  tab: Tab;
  panels: Record<string, boolean>;
  hidden: Record<string, boolean>;
  collapsed: Record<string, string[]>;
  // case spans already folded by default in the call graph (so the default applies only once)
  seeded: Record<string, string[]>;
  wide: boolean;
  view: TraceView;
  // wide value to restore when leaving the call graph; null when nothing is pending
  restoreWide: boolean | null;
  select: (task: string, cv?: string, run?: string) => void;
  focus: (run: string, span?: string, tab?: Tab) => void;
  panel: (run: string, open: boolean) => void;
  auto: (run: string) => void;
  toggle: (run: string, span: string) => void;
  seed: (run: string, spans: string[]) => void;
  setWide: (wide: boolean) => void;
  setView: (view: TraceView) => void;
  set: (patch: Partial<UI>) => void;
}
export const useUI = create<UI>((set, get) => ({
  task: globalThis.localStorage?.getItem('er-task') || '',
  cv: globalThis.localStorage?.getItem('er-cv') || '',
  run: '',
  span: '',
  page: 'chat',
  tab: 'trace',
  panels: {},
  hidden: {},
  collapsed: {},
  seeded: {},
  wide: store('er-wide') === '1',
  view: 'timeline',
  restoreWide: null,
  select: (task, cv = '', run = '') => {
    globalThis.localStorage?.setItem('er-task', task);
    globalThis.localStorage?.setItem('er-cv', cv);
    set({ task, cv, run, span: '', page: 'chat' });
  },
  focus: (run, span = '', tab = 'trace') =>
    set((s) => ({ run, span, tab, panels: { ...s.panels, [run]: true } })),
  panel: (run, open) =>
    set((s) => ({
      panels: { ...s.panels, [run]: open },
      hidden: open ? s.hidden : { ...s.hidden, [run]: true },
    })),
  auto: (run) => {
    const s = get();
    if (!s.hidden[run] && !s.panels[run]) set({ panels: { ...s.panels, [run]: true } });
  },
  toggle: (run, span) =>
    set((s) => {
      const folded = s.collapsed[run] ?? [];
      return {
        collapsed: {
          ...s.collapsed,
          [run]: folded.includes(span) ? folded.filter((x) => x !== span) : [...folded, span],
        },
      };
    }),
  seed: (run, spans) =>
    set((s) => {
      const done = s.seeded[run] ?? [];
      const fresh = spans.filter((x) => !done.includes(x));
      if (!fresh.length) return s;
      return {
        seeded: { ...s.seeded, [run]: [...done, ...fresh] },
        collapsed: { ...s.collapsed, [run]: [...new Set([...(s.collapsed[run] ?? []), ...fresh])] },
      };
    }),
  setWide: (wide) => {
    save('er-wide', wide ? '1' : '0');
    set({ wide, restoreWide: null });
  },
  // Entering the call graph widens the panel without persisting it and remembers the previous
  // value; leaving restores it. Choosing a width by hand in between wins (restoreWide is cleared).
  setView: (view) =>
    set((s) => {
      if (view === s.view) return s;
      if (view === 'graph') return { view, wide: true, restoreWide: s.wide };
      return { view, wide: s.restoreWide ?? s.wide, restoreWide: null };
    }),
  set: (patch) => set(patch),
}));
