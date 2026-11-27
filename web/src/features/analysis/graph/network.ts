// Cytoscape glue for the evidence graph: the stylesheet, the layered layout of the overview and the
// transitions into and out of focus mode. The geometry itself lives in focus.ts.
import cytoscape from 'cytoscape';
import dagre from 'cytoscape-dagre';
import { theme, type Theme } from '../../../theme';
import { FONT, nodeBox, type Measure } from '../callgraph/box';
import {
  cardText,
  citedCount,
  fitView,
  focusLayout,
  layoutPlan,
  neighbors,
  type Box,
  type GraphLike,
  type Point,
} from './focus';

cytoscape.use(dagre);

export const ZOOM = { min: 0.15, max: 2.5, fitMax: 1.5, pad: 28 };
const DOT = 21;
const FADE = 0.12;
const MOVE_MS = 450;
// widest card text: 24 full-width characters plus a little
export const CARD_TEXT = 280;

export const makeStyle = (t: Theme): cytoscape.StylesheetJson => [
  {
    selector: 'node',
    style: {
      shape: 'ellipse',
      'background-color': 'data(color)',
      width: DOT,
      height: DOT,
      'z-index-compare': 'manual',
      'z-index': 2,
      'transition-property': 'opacity',
      'transition-duration': 250,
    },
  },
  {
    selector: 'node.card',
    style: {
      shape: 'round-rectangle',
      width: 'data(w)',
      height: 'data(h)',
      'border-color': 'data(color)',
      'border-width': 1.5,
      label: 'data(card)',
      color: t.onColor,
      'font-family': FONT.family,
      'font-size': FONT.size,
      'font-weight': FONT.weight,
      'line-height': FONT.lineHeight,
      'text-wrap': 'wrap',
      'text-max-width': `${CARD_TEXT}px`,
      'text-overflow-wrap': 'anywhere',
      'text-valign': 'center',
      'text-halign': 'center',
      'z-index': 10,
    },
  },
  {
    selector: 'node.center',
    style: { 'border-color': t.gSelected, 'border-width': 3 },
  },
  {
    selector: 'edge',
    style: {
      'curve-style': 'bezier',
      'line-color': t.gEdge,
      'target-arrow-color': t.gEdge,
      'target-arrow-shape': 'triangle',
      width: 1.2,
      'z-index-compare': 'manual',
      'z-index': 1,
      'transition-property': 'opacity',
      'transition-duration': 250,
    },
  },
  {
    selector: 'edge[kind="similar"], edge[kind="verified_by"]',
    style: { 'line-style': 'dashed' },
  },
  {
    selector: 'edge[kind="refutes"], edge[kind="condition_mismatch"]',
    style: { 'line-color': t.gEdgeNegative, 'target-arrow-color': t.gEdgeNegative },
  },
  { selector: 'edge.ego', style: { width: 1.8, 'z-index': 5 } },
  // the edge-kind label exists only in focus mode, once the cards are in place
  {
    selector: 'edge.named',
    style: {
      label: 'data(label)',
      color: t.cgLabelText,
      'font-size': 10,
      'text-rotation': 'none',
      // mapped from data; the typings only allow a number here
      'text-margin-y': 'data(dy)' as unknown as number,
      'text-background-color': t.cgLabelBg,
      'text-background-opacity': 1,
      'text-background-padding': '3px',
      'text-background-shape': 'roundrectangle',
      'text-border-color': t.cgLabelBorder,
      'text-border-width': 1,
      'text-border-opacity': 1,
    },
  },
  { selector: '.faded', style: { opacity: FADE } },
];

export type Network = {
  cy: cytoscape.Core;
  // node positions of the overview, restored when focus mode ends
  overview: Map<string, Point>;
  // focused node id, '' for the overview
  applied: string;
  // bumped by every transition so that a stale animation callback does nothing
  gen: number;
};

// Dot positions of the overview, flowing top to bottom from input to output. The layout runs on a
// headless copy whose edges point from the upstream kind to the downstream kind and which has the
// invisible guide nodes of layoutPlan, so the picture keeps its kind order whatever direction the
// data points; the graph on screen keeps its own edges.
export function layered(graph: GraphLike): Map<string, Point> {
  const plan = layoutPlan(graph);
  const cy = cytoscape({
    headless: true,
    styleEnabled: true,
    elements: [
      ...plan.nodes.map((id) => ({ data: { id } })),
      ...plan.guides.map((id) => ({ data: { id }, classes: 'guide' })),
      ...plan.edges.map((e, i) => ({ data: { id: `e${i}`, ...e } })),
    ],
    style: [
      { selector: 'node', style: { width: DOT, height: DOT } },
      { selector: 'node.guide', style: { width: 1, height: 1 } },
    ],
  });
  cy.layout({
    name: 'dagre',
    rankDir: 'TB',
    nodeSep: 26,
    rankSep: 26,
    edgeWeight: (e: cytoscape.EdgeSingular) => e.data('weight'),
    nodeDimensionsIncludeLabels: false,
    animate: false,
    fit: false,
  } as cytoscape.LayoutOptions).run();
  const out = new Map<string, Point>();
  for (const id of plan.nodes) out.set(id, { ...cy.getElementById(id).position() });
  cy.destroy();
  return out;
}

export function createNetwork(
  container: HTMLElement,
  elements: cytoscape.ElementDefinition[],
  graph: GraphLike,
) {
  const cy = cytoscape({
    container,
    elements,
    style: makeStyle(theme()),
    minZoom: ZOOM.min,
    maxZoom: ZOOM.max,
    autounselectify: true,
  });
  const net: Network = { cy, overview: new Map(), applied: '', gen: 0 };
  if (!cy.nodes().length) return net;
  const at = layered(graph);
  cy.nodes().forEach((n) => {
    const p = at.get(n.id()) ?? { x: 0, y: 0 };
    n.position(p);
    net.overview.set(n.id(), { ...p });
  });
  // A node dragged in the overview stays where it was dropped until the graph itself changes; a
  // card dragged in focus mode only moves for as long as that focus lasts.
  cy.on('dragfree', 'node', (e) => {
    if (!net.applied) net.overview.set(e.target.id(), { ...e.target.position() });
  });
  showView(net, overviewBox(net), false);
  return net;
}

const overviewBox = (net: Network): Box => {
  const r = DOT / 2;
  const xs = [...net.overview.values()];
  return {
    x1: Math.min(...xs.map((p) => p.x)) - r,
    y1: Math.min(...xs.map((p) => p.y)) - r,
    x2: Math.max(...xs.map((p) => p.x)) + r,
    y2: Math.max(...xs.map((p) => p.y)) + r,
  };
};

function showView(net: Network, box: Box, animate: boolean, done?: () => void) {
  const { cy } = net;
  const view = fitView(box, { w: cy.width(), h: cy.height() }, ZOOM.pad, ZOOM.min, ZOOM.fitMax);
  if (!animate) {
    cy.viewport(view);
    done?.();
    return;
  }
  cy.animate(view, { duration: MOVE_MS, easing: 'ease-in-out-cubic', complete: done });
}

function move(net: Network, targets: Map<string, Point>, animate: boolean) {
  net.cy.nodes().forEach((n) => {
    const to = targets.get(n.id());
    if (!to) return;
    n.stop(true);
    const at = n.position();
    if (at.x === to.x && at.y === to.y) return;
    if (animate) n.animate({ position: to }, { duration: MOVE_MS, easing: 'ease-in-out-cubic' });
    else n.position(to);
  });
}

// Re-fits the overview (used after a resize while no focus is active).
export function fitOverview(net: Network) {
  if (!net.applied && net.overview.size) showView(net, overviewBox(net), false);
}

// Shows `id` and its direct neighbors as cards on a ring in the middle of the graph; everything
// else fades but keeps its place.
export function showFocus(
  net: Network,
  id: string,
  graph: GraphLike,
  measure: Measure,
  animate: boolean,
) {
  const { cy } = net;
  const centerNode = cy.getElementById(id);
  if (centerNode.empty()) return;
  const gen = ++net.gen;
  cy.stop(true);
  net.applied = id;
  const ids = neighbors(graph, id);
  const ego = [id, ...ids];
  const byId = new Map((graph.nodes ?? []).map((n) => [n.id, n]));
  const sizes = ego.map((x) => {
    const node = byId.get(x)!;
    const { lines, width, height } = nodeBox(
      cardText(node, citedCount(graph, x)).join('\n'),
      measure,
      CARD_TEXT,
    );
    cy.getElementById(x).data({ card: lines.join('\n'), w: width, h: height });
    return { w: width, h: height };
  });
  const ring = focusLayout(sizes[0], sizes.slice(1));
  const box = overviewBox(net);
  const mid = { x: (box.x1 + box.x2) / 2, y: (box.y1 + box.y2) / 2 };
  const targets = new Map(net.overview);
  targets.set(id, mid);
  ids.forEach((x, i) =>
    targets.set(x, { x: mid.x + ring.positions[i].x, y: mid.y + ring.positions[i].y }),
  );
  const egoSet = new Set(ego);
  cy.batch(() => {
    cy.elements().removeClass('card center faded ego named');
    cy.nodes().forEach((n) => {
      if (egoSet.has(n.id())) n.addClass('card');
      else n.addClass('faded');
    });
    centerNode.addClass('center');
    // several edges between the same two nodes put their labels on separate lines
    const lanes = new Map<string, number>();
    cy.edges().forEach((e) => {
      const s = e.source().id();
      const t = e.target().id();
      if ((s !== id && t !== id) || !egoSet.has(s) || !egoSet.has(t)) {
        e.addClass('faded');
        return;
      }
      const pair = [s, t].sort().join('|');
      const lane = lanes.get(pair) ?? 0;
      lanes.set(pair, lane + 1);
      e.data('dy', lane * 16);
      e.addClass('ego');
    });
  });
  move(net, targets, animate);
  const content: Box = {
    x1: Math.min(...sizes.map((s, i) => targets.get(ego[i])!.x - s.w / 2)),
    y1: Math.min(...sizes.map((s, i) => targets.get(ego[i])!.y - s.h / 2)),
    x2: Math.max(...sizes.map((s, i) => targets.get(ego[i])!.x + s.w / 2)),
    y2: Math.max(...sizes.map((s, i) => targets.get(ego[i])!.y + s.h / 2)),
  };
  showView(net, content, animate, () => {
    if (gen !== net.gen) return;
    cy.edges('.ego').addClass('named');
  });
}

// Back to the overview: nodes return to their layout positions, fading and labels are removed.
export function clearFocus(net: Network, animate: boolean) {
  const { cy } = net;
  ++net.gen;
  cy.stop(true);
  net.applied = '';
  cy.batch(() => {
    cy.elements().removeClass('card center faded ego named');
  });
  move(net, net.overview, animate);
  showView(net, overviewBox(net), animate);
}
