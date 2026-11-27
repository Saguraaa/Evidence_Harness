import { describe, expect, it } from 'vitest';
import { BOX, FONT, nodeBox, wrapLines } from './box';

// 7px per character; CJK would be wider in a browser but the proportions are what matter here
const measure = (text: string) => text.length * 7;

describe('node box', () => {
  it('is wider and taller for a long two-line label than for a short one-line label', () => {
    const short = nodeBox('read_file', measure);
    const long = nodeBox('get_evidence_detail_with_long_name\nnotes/summary.md', measure);
    expect(short).toMatchObject({ width: BOX.minW, height: BOX.minH });
    expect(long.width).toBeGreaterThan(short.width);
    expect(long.height).toBeGreaterThan(short.height);
  });
  it('gives every line its own row of the box', () => {
    const box = nodeBox('name\nsubtitle', measure);
    expect(box.lines).toEqual(['name', 'subtitle']);
    expect(box.height).toBeGreaterThanOrEqual(
      Math.ceil(2 * FONT.size * FONT.lineHeight) + 2 * BOX.padY,
    );
    const three = nodeBox('a\nb\nc', measure);
    expect(three.height).toBeGreaterThan(box.height);
  });
  it('wraps a line wider than the maximum text width instead of growing forever', () => {
    const lines = wrapLines('x'.repeat(100), BOX.maxText, measure);
    expect(lines.length).toBeGreaterThan(1);
    expect(lines.every((l) => measure(l) <= BOX.maxText)).toBe(true);
    expect(lines.join('')).toBe('x'.repeat(100));
    const box = nodeBox('x'.repeat(100), measure);
    expect(box.width).toBe(Math.ceil(Math.max(...lines.map(measure)) + 2 * BOX.padX));
  });
});
