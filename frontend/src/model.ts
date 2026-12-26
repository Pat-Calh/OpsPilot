export type Host = {
  name: string;
  role: string;
  cpu: number;
  memory: number;
  status: string;
  uptime: string;
};
export type Incident = {
  id: number;
  title: string;
  host: string;
  severity: string;
  status: 'open' | 'acknowledged' | 'resolved';
  created_at: string;
};
export type Audit = {
  id: number;
  incident_id: number;
  action: string;
  created_at: string;
};
export type Synthetic = {
  mode: 'synthetic';
  hosts: Host[];
  incidents: Incident[];
  audit: Audit[];
  runbook: { title: string; hypothesis: string; steps: string[]; mode: string };
};
export type Evidence = {
  comparison: string;
  threshold_pct: number;
  readings: { observed_at: string; cpu_pct: number }[];
};
export type LabIncident = Incident & {
  evidence: Evidence;
  recovery_evidence: Evidence | null;
  recovered: boolean;
  can_resolve: boolean;
  checklist: string[];
};
export type Metric = 'cpu_pct' | 'memory_pct' | 'disk_pct';
export type Sample = { observed_at: string } & Record<Metric, number | null>;
export type Lab = {
  mode: 'lab';
  host_id: string;
  freshness: 'unknown' | 'fresh' | 'stale';
  last_sample_at: string | null;
  window_start: string;
  as_of: string;
  samples: Sample[];
  incidents: LabIncident[];
  audit: Audit[];
};
export type Dashboard = Synthetic | Lab;
export function summarize(d: Synthetic) {
  return {
    hosts: d.hosts.length,
    healthy: d.hosts.filter((h) => h.status === 'healthy').length,
    active: d.incidents.filter((i) => i.status !== 'resolved').length,
  };
}
export function nextAction(
  status: Incident['status'],
): 'acknowledge' | 'resolve' | null {
  return status === 'open'
    ? 'acknowledge'
    : status === 'acknowledged'
      ? 'resolve'
      : null;
}
export function series(
  data: Pick<Lab, 'window_start' | 'as_of' | 'samples'>,
  metric: Metric,
) {
  const start = Date.parse(data.window_start);
  const end = Math.max(
    Date.parse(data.as_of),
    Date.parse(data.samples.at(-1)?.observed_at ?? data.as_of),
  );
  const segments: { x: number; y: number; title: string }[][] = [];
  let previous = -Infinity;
  for (const sample of data.samples) {
    const value = sample[metric];
    if (value == null) {
      previous = -Infinity;
      continue;
    }
    const time = Date.parse(sample.observed_at);
    if (time - previous > 45000) segments.push([]);
    segments
      .at(-1)!
      .push({
        x: (300 * (time - start)) / (end - start),
        y: 100 - value,
        title: sample.observed_at + ' · ' + value + '%',
      });
    previous = time;
  }
  return segments;
}
