// Chart, trace and graph colors are CSS variables on :root (app.css). Canvas renderers (ECharts,
// Cytoscape) cannot read var(), so this resolves them once per render into a typed object.
const vars = {
  // span kinds
  run: '--c-run',
  tool: '--c-tool',
  case: '--c-case',
  step: '--c-step',
  model: '--c-model',
  wait: '--c-wait',
  session: '--c-session',
  error: '--c-error',
  // chart chrome
  grid: '--c-grid',
  axis: '--c-axis',
  state: '--c-state',
  accent: '--c-accent',
  accentSoft: '--c-accent-soft',
  accentBand: '--c-accent-band',
  accentStrip: '--c-accent-strip',
  accentHeader: '--c-accent-header',
  accentInk: '--c-accent-ink',
  queueKnown: '--c-queue-known',
  queueUnknown: '--c-queue-unknown',
  queueHatch: '--c-queue-hatch',
  running: '--c-running',
  runningRing: '--c-running-ring',
  onColor: '--c-on-color',
  // evidence graph
  gAnswer: '--g-answer',
  gClaim: '--g-claim',
  gExcerpt: '--g-excerpt',
  gSource: '--g-source',
  gStep: '--g-step',
  gEdge: '--g-edge',
  gEdgeNegative: '--g-edge-negative',
  gSelected: '--g-selected',
  gLabel: '--g-label',
  // call graph
  cgEdge: '--cg-edge',
  cgEdgeSeq: '--cg-edge-seq',
  cgEdgeInfer: '--cg-edge-infer',
  cgLabelBg: '--cg-label-bg',
  cgLabelBorder: '--cg-label-border',
  cgLabelText: '--cg-label-text',
} as const;
export type Theme = { [K in keyof typeof vars]: string };
export type ReadVar = (name: string) => string;

// Used when a variable cannot be read (no document: vitest, SSR). A test checks that these equal
// the :root definitions in app.css, so the two cannot drift apart silently.
export const fallback: Theme = {
  run: '#365c76',
  tool: '#5d65ad',
  case: '#177a77',
  step: '#248477',
  model: '#66759f',
  wait: '#ba7b29',
  session: '#8497a9',
  error: '#ad4949',
  grid: '#e7edf1',
  axis: '#728291',
  state: '#147b71',
  accent: '#146c65',
  accentSoft: 'rgba(20, 108, 101, 0.11)',
  accentBand: 'rgba(20, 108, 101, 0.07)',
  accentStrip: 'rgba(20, 108, 101, 0.18)',
  accentHeader: 'rgba(20, 108, 101, 0.28)',
  accentInk: '#0e343e',
  queueKnown: '#aebdc9',
  queueUnknown: '#e1e8ed',
  queueHatch: '#8395a3',
  running: '#5389ad',
  runningRing: '#9ac3dd',
  onColor: '#fff',
  gAnswer: '#425b75',
  gClaim: '#645ba2',
  gExcerpt: '#1b8175',
  gSource: '#3276a3',
  gStep: '#9b672f',
  gEdge: '#a4b4c0',
  gEdgeNegative: '#b26c50',
  gSelected: '#073c44',
  gLabel: '#233947',
  cgEdge: '#7f95a4',
  cgEdgeSeq: '#a9b9c5',
  cgEdgeInfer: '#b08a55',
  cgLabelBg: '#fff',
  cgLabelBorder: '#b7c8d0',
  cgLabelText: '#243b4a',
};
export const cssVars: Readonly<Record<keyof Theme, string>> = vars;

const fromDocument: ReadVar = (name) =>
  typeof document === 'undefined'
    ? ''
    : getComputedStyle(document.documentElement).getPropertyValue(name);

// Tests inject `read`; a variable that reads as empty falls back to its default.
export function theme(read: ReadVar = fromDocument): Theme {
  const out = { ...fallback };
  for (const key of Object.keys(vars) as (keyof Theme)[]) {
    const value = read(vars[key]).trim();
    if (value) out[key] = value;
  }
  return out;
}
