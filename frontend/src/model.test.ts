import { describe, it, expect } from 'vitest';
import { nextAction, summarize, series, type Synthetic } from './model';
describe('incident workflow', () => {
  it('permits only sequential actions', () => {
    expect(nextAction('open')).toBe('acknowledge');
    expect(nextAction('acknowledged')).toBe('resolve');
    expect(nextAction('resolved')).toBeNull();
  });
  it('counts only unresolved incidents', () => {
    const d = {
      hosts: [{ status: 'healthy' }, { status: 'degraded' }],
      incidents: [{ status: 'open' }, { status: 'resolved' }],
    } as Synthetic;
    expect(summarize(d)).toEqual({ hosts: 2, healthy: 1, active: 1 });
  });
});

// Distinguish an allowed 45-second interval from a 46-second gap.
it('breaks lines after missing values or gaps over 45 seconds and preserves zero', () => {
  const stamp = (t: number) => new Date(t * 1000).toISOString();
  const samples = [0, 45, 91, 92, 93].map((t) => ({
    observed_at: stamp(t),
    cpu_pct: t === 92 ? null : t,
    memory_pct: null,
    disk_pct: 0,
  }));
  const data = { window_start: stamp(0), as_of: stamp(100), samples };
  const lines = series(data, 'cpu_pct');
  expect(lines.map((s) => s.length)).toEqual([2, 1, 1]);
  expect(lines[0][0]).toMatchObject({ x: 0, y: 100 });
  expect(lines[0][1]).toMatchObject({ x: 135, y: 55 });
  expect(series(data, 'memory_pct')).toEqual([]);
  expect(series({ ...data, samples: [] }, 'disk_pct')).toEqual([]);
});
