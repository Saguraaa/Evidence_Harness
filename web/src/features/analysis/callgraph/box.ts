// Node text box for the call graph. Cytoscape cannot size a node to a wrapped, multi-line label
// reliably, so each node's width/height is measured here (before the layout runs) from the exact
// font the stylesheet uses and handed to Cytoscape as data.
export type Measure = (text: string) => number;
// The same font is used for the stylesheet and for measuring.
export const FONT = {
  family: 'Inter, "Segoe UI", "Microsoft YaHei UI", sans-serif',
  size: 11,
  weight: 400,
  // multiple of the font size between two lines of a label
  lineHeight: 1.35,
};
export const BOX = { maxText: 220, padX: 14, padY: 10, minW: 96, minH: 36 };

let canvas: CanvasRenderingContext2D | null | undefined;
// Width of one line in the stylesheet's font, measured on a canvas.
export const measureText: Measure = (line) => {
  canvas ??= document.createElement('canvas').getContext('2d');
  if (!canvas) return line.length * FONT.size;
  canvas.font = `${FONT.weight} ${FONT.size}px ${FONT.family}`;
  return canvas.measureText(line).width;
};

// Wraps like Cytoscape's `text-wrap: wrap` with `text-overflow-wrap: anywhere`: a line that is
// wider than max is broken between characters, and "\n" always starts a new line.
export function wrapLines(text: string, max: number, measure: Measure): string[] {
  const lines: string[] = [];
  for (const line of text.split('\n')) {
    if (measure(line) <= max) {
      lines.push(line);
      continue;
    }
    let row = '';
    for (const ch of line) {
      if (row && measure(row + ch) > max) {
        lines.push(row);
        row = ch;
      } else row += ch;
    }
    if (row) lines.push(row);
  }
  return lines;
}

// max: widest text line before wrapping; must equal the stylesheet's text-max-width for the node.
export function nodeBox(text: string, measure: Measure, max = BOX.maxText) {
  const lines = wrapLines(text, max, measure);
  const textWidth = Math.max(0, ...lines.map(measure));
  const textHeight = lines.length * FONT.size * FONT.lineHeight;
  return {
    lines,
    width: Math.max(BOX.minW, Math.ceil(textWidth + 2 * BOX.padX)),
    height: Math.max(BOX.minH, Math.ceil(textHeight + 2 * BOX.padY)),
  };
}
