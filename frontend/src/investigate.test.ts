import { expect, it } from 'vitest';
import type { SimIncident, LabIncident } from './model';
import { investigate, reportText } from './investigate';
const seed: SimIncident = {
  id: 1,
  host: 'db-server-01',
  title: 'Database connection pressure',
  severity: 'high',
  created_at: '2026-01-01T00:00:00Z',
  status: 'open',
  kind: null,
  recovered: null,
  started: '',
  deadline: '',
};
const lab: LabIncident = {
  id: 2,
  host: 'lab-01',
  title: 'CPU',
  severity: 'high',
  created_at: seed.created_at,
  status: 'acknowledged',
  checklist: [],
  recovered: true,
  can_resolve: true,
  evidence: {
    comparison: '>=',
    threshold_pct: 90,
    readings: [{ observed_at: seed.created_at, cpu_pct: 96 }],
  },
  recovery_evidence: {
    comparison: '<',
    threshold_pct: 80,
    readings: [{ observed_at: '2026-01-01T00:01:00Z', cpu_pct: 40 }],
  },
};
it.each(['cpu', 'memory', 'disk', 'outage'])(
  'routes %s by recorded kind',
  (kind) => {
    const result = investigate(
      { ...seed, kind, started: seed.created_at, deadline: 'later' },
      false,
    );
    expect(result.kind).toBe(kind);
    expect(result.source).toBe('Synthetic exercise');
    expect(reportText(kind, result, 'now')).toContain(
      'Scheduled recovery later',
    );
  },
);
it('separates seed evidence from unknown cases', () => {
  expect(investigate(seed, false).kind).toBe('database');
  const other = investigate({ ...seed, title: 'Other' }, false);
  expect(other.kind).toBe('unknown');
  expect(other.sections.some((s) => s.title.includes('Linux'))).toBe(false);
});
it('preserves opening and recovery history without implying stale recovery', () => {
  for (const [offline, fresh] of [
    [true, 'fresh'],
    [false, 'stale'],
  ] as const) {
    const report = reportText(
      lab.title,
      investigate(lab, offline, fresh),
      'now',
    );
    expect(report).toContain('96% CPU');
    expect(report).toContain('40% CPU');
    expect(report).toContain('Current recovery unverified');
  }
  expect(
    reportText(lab.title, investigate(lab, false, 'fresh'), 'now'),
  ).toContain('Recovery verified');
});
