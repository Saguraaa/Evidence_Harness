import { useEffect, useMemo, useRef } from 'react';
import cytoscape, { type ElementDefinition } from 'cytoscape';
import dagre from 'cytoscape-dagre';
import { Icon } from '../../../components';
import { useUI } from '../../../ui';
import { kindColors, type Row } from '../model';
import { theme, type Theme } from '../../../theme';
import { BOX, FONT, measureText, nodeBox, type Measure } from './box';
import { callGraph } from './callGraph';

cytoscape.use(dagre);

const MAX_STEPS = 8;
// expand/collapse buttons are HTML overlays of a fixed on-screen size
const TOGGLE = 24;
const text = (s: string, n = 22) => (s.length > n ? s.slice(0, n - 1) + '…' : s);
type Graph = ReturnType<typeof callGraph>;

export function elements(
  { nodes, edges }: Graph,
  measure: Measure,
  colors = kindColors(),
): ElementDefinition[] {
  return [
    ...nodes.map((n): ElementDefinition => {
      const s = n.span;
      if (!s)
        return {
          data: { id: n.id, label: n.note, tip: n.note },
          classes: 'junction',
          selectable: false,
          grabbable: false,
        };
      const flags = [s.status === 'error' && 'error', s.status === 'running' && 'running'];
      const label = n.short
        ? `${text(n.label)}
${n.short}`
        : text(n.label);
      const { width, height } = nodeBox(label, measure);
      return {
        data: {
          id: n.id,
          label,
          width,
          height,
          color: colors[s.kind],
          tip: [n.label, s.status, n.inferred && '推断关联'].filter(Boolean).join(' · '),
        },
        classes: ['span', n.inferred && 'inferred', ...flags].filter(Boolean).join(' '),
        grabbable: false,
      };
    }),
    ...edges.map((e) => ({
      data: { id: e.id, source: e.source, target: e.target, label: e.label },
      classes: `${e.type} ${e.inferred ? 'inferred' : ''}`,
    })),
  ];
}

// Layout depends on this key; anything else (status, running outline) is patched in place.
const structure = (els: ElementDefinition[]) =>
  els
    .map((e) => `${e.data.id}|${e.data.label}|${e.data.source ?? ''}|${e.data.target ?? ''}`)
    .join('\n');

export const makeStyle = (t: Theme): cytoscape.StylesheetJson => [
  {
    selector: 'node.span',
    style: {
      shape: 'round-rectangle',
      'background-color': 'data(color)',
      'border-color': 'data(color)',
      'border-width': 1.5,
      label: 'data(label)',
      color: t.onColor,
      'font-family': FONT.family,
      'font-size': FONT.size,
      'font-weight': FONT.weight,
      'line-height': FONT.lineHeight,
      'text-wrap': 'wrap',
      'text-max-width': `${BOX.maxText}px`,
      'text-overflow-wrap': 'anywhere',
      'text-valign': 'center',
      'text-halign': 'center',
      // measured from the label before the layout runs (see box.ts)
      width: 'data(width)',
      height: 'data(height)',
    },
  },
  { selector: 'node.inferred', style: { 'border-style': 'dashed', 'border-width': 2 } },
  { selector: 'node.error', style: { 'border-color': t.error, 'border-width': 3 } },
  {
    selector: 'node.running',
    style: {
      'border-color': t.runningRing,
      'border-width': 3,
      'underlay-color': t.running,
      'underlay-opacity': 0.35,
      'underlay-padding': 5,
      'underlay-shape': 'round-rectangle',
    },
  },
  {
    selector: 'node.chosen',
    style: {
      'border-color': t.accentInk,
      'border-width': 4,
      'underlay-color': t.accent,
      'underlay-opacity': 0.3,
      'underlay-padding': 5,
      'underlay-shape': 'round-rectangle',
    },
  },
  {
    selector: 'node.junction',
    style: {
      shape: 'ellipse',
      width: 9,
      height: 9,
      'background-color': t.session,
      label: 'data(label)',
      color: t.accent,
      'font-size': 10,
      'font-weight': 700,
      'text-valign': 'center',
      'text-halign': 'right',
      'text-margin-x': 6,
      events: 'no',
    },
  },
  {
    selector: 'edge',
    style: {
      'curve-style': 'bezier',
      'line-color': t.cgEdge,
      'target-arrow-color': t.cgEdge,
      'target-arrow-shape': 'triangle',
      'arrow-scale': 0.9,
      width: 1.6,
      color: t.cgLabelText,
      'font-size': 10,
      'text-rotation': 'none',
      'text-background-color': t.cgLabelBg,
      'text-background-opacity': 1,
      'text-background-padding': '3px',
      'text-background-shape': 'roundrectangle',
      'text-border-color': t.cgLabelBorder,
      'text-border-width': 1,
      'text-border-opacity': 1,
    },
  },
  // the one edge whose label (input summary of its target) is showing: hovered or selected node's
  {
    selector: 'edge.shown',
    style: {
      label: 'data(label)',
      'z-index-compare': 'manual',
      'z-index': 999,
      'line-color': t.accent,
      'target-arrow-color': t.accent,
    },
  },
  {
    selector: 'edge.sequence',
    style: {
      'line-style': 'dashed',
      width: 1,
      'line-color': t.cgEdgeSeq,
      'target-arrow-color': t.cgEdgeSeq,
      'arrow-scale': 0.8,
    },
  },
  {
    selector: 'edge.inferred',
    style: {
      'line-style': 'dashed',
      'line-color': t.cgEdgeInfer,
      'target-arrow-color': t.cgEdgeInfer,
    },
  },
  { selector: 'edge.sequence.inferred', style: { 'line-style': 'dotted' } },
];

function fit(cy: cytoscape.Core) {
  if (!cy.elements().length) return;
  cy.fit(cy.elements(), 24);
  if (cy.zoom() > 1) {
    cy.zoom(1);
    cy.center();
  }
}
// Shows the input-summary label on the incoming edge of one node (and raises that edge); every
// other edge stays unlabelled.
function showEdge(cy: cytoscape.Core, id: string) {
  cy.edges().removeClass('shown');
  if (id) cy.getElementById(id).incomers('edge').first().addClass('shown');
}

export function CallGraphView({
  rows,
  all,
  now,
  current,
  run,
}: {
  // visible rows (collapsed subtrees removed) and the full row list
  rows: Row[];
  all: Row[];
  now: number;
  current: string;
  run: string;
}) {
  const el = useRef<HTMLDivElement>(null);
  const cyRef = useRef<cytoscape.Core | null>(null);
  const laidOut = useRef('');
  const touched = useRef(false);
  const runRef = useRef(run);
  runRef.current = run;
  const currentRef = useRef(current);
  currentRef.current = current;
  const hover = useRef('');
  const buttons = useRef(new Map<string, HTMLButtonElement>());
  const redraw = useRef(() => {});
  const seed = useUI((s) => s.seed);
  const graph = useMemo(() => callGraph(rows, now), [rows, now]);
  const contents = useMemo(() => elements(graph, measureText), [graph]);
  // Cases with many steps start folded in the graph; the choice is applied once per case, after
  // which the shared collapsed state is the only source of truth.
  const big = useMemo(() => {
    const steps = new Map<string, number>();
    for (const r of all) {
      const p = r.span.parent_span_id;
      if (p && r.span.kind === 'step') steps.set(p, (steps.get(p) ?? 0) + 1);
    }
    return all
      .filter((r) => r.span.kind === 'case' && (steps.get(r.span.id) ?? 0) > MAX_STEPS)
      .map((r) => r.span.id);
  }, [all]);
  const bigKey = big.join();
  useEffect(() => {
    if (big.length) seed(run, big);
  }, [bigKey, run, seed]);
  useEffect(() => {
    const target = el.current!;
    const cy = cytoscape({
      container: target,
      style: makeStyle(theme()),
      minZoom: 0.15,
      maxZoom: 2.5,
      autoungrabify: true,
    });
    cyRef.current = cy;
    laidOut.current = '';
    touched.current = false;
    cy.on('tap', 'node.span', (e) => useUI.getState().set({ span: e.target.id() }));
    cy.on('mouseover', 'node', (e) => {
      target.title = String(e.target.data('tip') ?? '');
    });
    cy.on('mouseout', 'node', () => {
      target.title = '';
    });
    cy.on('mouseover', 'node.span', (e) => {
      hover.current = e.target.id();
      showEdge(cy, hover.current);
    });
    cy.on('mouseout', 'node.span', () => {
      hover.current = '';
      showEdge(cy, currentRef.current);
    });
    // Each expand/collapse button follows the top-right corner of its node, at a fixed on-screen
    // size; positions are written straight to the DOM, at most once per animation frame.
    let frame = 0;
    const place = () => {
      frame = 0;
      const w = cy.width();
      const h = cy.height();
      for (const [id, button] of buttons.current) {
        const node = cy.getElementById(id);
        if (node.empty()) {
          button.style.visibility = 'hidden';
          continue;
        }
        const box = node.renderedBoundingBox({
          includeLabels: false,
          includeOverlays: false,
          includeUnderlays: false,
        });
        const x = box.x2 - TOGGLE / 2;
        const y = box.y1 - TOGGLE / 2;
        button.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
        button.style.visibility =
          x + TOGGLE > 0 && x < w && y + TOGGLE > 0 && y < h ? 'visible' : 'hidden';
      }
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(place);
    };
    redraw.current = schedule;
    cy.on('render pan zoom resize position', schedule);
    const mark = () => {
      touched.current = true;
    };
    target.addEventListener('wheel', mark, { passive: true });
    target.addEventListener('pointerdown', mark);
    const ro = new ResizeObserver(() => {
      cy.resize();
      if (!touched.current) fit(cy);
    });
    ro.observe(target);
    return () => {
      ro.disconnect();
      cancelAnimationFrame(frame);
      redraw.current = () => {};
      target.removeEventListener('wheel', mark);
      target.removeEventListener('pointerdown', mark);
      cy.destroy();
      cyRef.current = null;
    };
  }, []);
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    const key = structure(contents);
    if (key === laidOut.current) {
      cy.batch(() => {
        for (const c of contents) {
          const ele = cy.getElementById(String(c.data.id));
          ele.data(c.data);
          // keep the selection highlight, which is managed by the effect below
          ele.classes(`${c.classes ?? ''}${ele.hasClass('chosen') ? ' chosen' : ''}`);
        }
      });
      redraw.current();
      return;
    }
    laidOut.current = key;
    cy.batch(() => {
      cy.elements().remove();
      cy.add(contents);
    });
    // node width/height already include the measured text box, so the layout must not add labels
    const layout = cy.layout({
      name: 'dagre',
      rankDir: 'TB',
      nodeSep: 36,
      rankSep: 72,
      edgeSep: 12,
      nodeDimensionsIncludeLabels: false,
      animate: false,
      fit: false,
    } as cytoscape.LayoutOptions);
    layout.one('layoutstop', () => {
      touched.current = false;
      fit(cy);
      redraw.current();
    });
    layout.run();
  }, [contents]);
  // selection only restyles the graph: it never re-lays-out or moves the viewport
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.nodes().removeClass('chosen');
    cy.getElementById(current).addClass('chosen');
    showEdge(cy, hover.current || current);
  }, [current, contents]);
  return (
    <>
      <div className="callgraph" role="group" aria-label="调用图">
        <div className="callgraph-canvas" ref={el} />
        <div className="callgraph-overlay">
          {graph.nodes
            .filter((n) => n.expandable)
            .map((n) => (
              <button
                key={n.id}
                type="button"
                ref={(button) => {
                  if (button) buttons.current.set(n.id, button);
                  else buttons.current.delete(n.id);
                }}
                className={`cg-toggle ${n.collapsed ? '' : 'open'}`}
                aria-label={n.collapsed ? '展开' : '折叠'}
                title={n.collapsed ? '展开子节点' : '折叠子节点'}
                onPointerDown={(e) => e.stopPropagation()}
                onMouseDown={(e) => e.stopPropagation()}
                onClick={(e) => {
                  e.stopPropagation();
                  useUI.getState().toggle(runRef.current, n.id);
                }}
              >
                <Icon name="chevron" size={14} />
              </button>
            ))}
        </div>
      </div>
      <div className="legend-line">
        <span>
          <i className="call" /> 调用
        </span>
        <span>
          <i className="seq" /> 先后顺序
        </span>
        <span>
          <i className="infer" /> 推断关联
        </span>
        <span>
          <i className="err" /> 错误
        </span>
        <span>
          <i className="group" /> 并行（分叉/汇合）
        </span>
      </div>
    </>
  );
}
