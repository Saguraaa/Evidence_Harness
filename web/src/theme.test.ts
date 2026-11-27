import { describe, expect, it } from 'vitest';
import css from './app.css?raw';
import { cssVars, fallback, theme } from './theme';
import { kindColors } from './features/analysis/model';

const injected = Object.fromEntries(
  Object.entries(cssVars).map(([key, name]) => [name, `inject-${key}`]),
);
const read = (name: string) => injected[name] ?? '';

describe('theme', () => {
  it('returns the injected values for every variable', () => {
    const t = theme(read);
    for (const key of Object.keys(cssVars) as (keyof typeof cssVars)[])
      expect(t[key]).toBe(`inject-${key}`);
  });
  it('trims what the browser returns and falls back per variable', () => {
    const t = theme((name) => (name === '--c-run' ? '  #123456\n' : ''));
    expect(t.run).toBe('#123456');
    expect(t.tool).toBe(fallback.tool);
  });
  it('works without a document', () => {
    expect(theme()).toEqual(fallback);
  });
  it('builds the span-kind colors from the theme', () => {
    const t = theme(read);
    expect(kindColors(t)).toEqual({
      run: 'inject-run',
      tool: 'inject-tool',
      case: 'inject-case',
      step: 'inject-step',
      model: 'inject-model',
      wait: 'inject-wait',
      session: 'inject-session',
    });
  });
  it('keeps the fallback table equal to the :root definitions in app.css', () => {
    const root = css.slice(css.indexOf(':root'), css.indexOf('\n}', css.indexOf(':root')));
    for (const key of Object.keys(cssVars) as (keyof typeof cssVars)[]) {
      const match = root.match(new RegExp(`${cssVars[key]}:\s*([^;]+);`));
      expect(match, cssVars[key]).not.toBeNull();
      expect(match![1].replace(/\s+/g, ' ').trim(), cssVars[key]).toBe(fallback[key]);
    }
  });
});
