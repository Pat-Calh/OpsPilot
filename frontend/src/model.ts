export type Role = 'viewer' | 'operator' | 'admin';
export type User = { username: string; role: Role; expires: number };
export type Host = {
  name: string;
  role: string;
  cpu: number | null;
  memory: number | null;
  disk: number | null;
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
export type SimIncident = Incident & {
  kind: string | null;
  guidance?: string;
  started: string;
  deadline: string;
  recovered: string | null;
};
export type ChartData = Pick<Lab, 'window_start' | 'as_of' | 'samples'>;
export type Audit = {
  id: number;
  incident_id: number;
  action: string;
  actor: string | null;
  created_at: string;
};
export type Synthetic = {
  mode: 'synthetic';
  hosts: Host[];
  chart: ChartData & { host: string; latest: SimIncident | null };
  incidents: SimIncident[];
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
// Checking mode tells TypeScript which fields are safe to read on the response.
export type Dashboard = Synthetic | Lab;
// Only synthetic hosts have health labels. A fresh lab sample can still show high CPU.
export function summarize(d: Synthetic) {
  return {
    hosts: d.hosts.length,
    healthy: d.hosts.filter((h) => h.status === 'healthy').length,
    active: d.incidents.filter((i) => i.status !== 'resolved').length,
  };
}
// Suggest a button label. The API decides whether to accept the action.
export function nextAction(
  status: Incident['status'],
): 'acknowledge' | 'resolve' | null {
  return status === 'open'
    ? 'acknowledge'
    : status === 'acknowledged'
      ? 'resolve'
      : null;
}
// Turn one metric into separate lines for uninterrupted periods of reporting.
export function series(
  data: Pick<Lab, 'window_start' | 'as_of' | 'samples'>,
  metric: Metric,
) {
  const start = Date.parse(data.window_start);
  // The collector clock can run a few seconds ahead. Keep its latest point in view.
  const end = Math.max(
    Date.parse(data.as_of),
    Date.parse(data.samples.at(-1)?.observed_at ?? data.as_of),
  );
  const segments: { x: number; y: number; title: string }[][] = [];
  let previous = -Infinity;
  for (const sample of data.samples) {
    const value = sample[metric];
    // Missing values break the line. Zero is a valid reading.
    if (value == null) {
      previous = -Infinity;
      continue;
    }
    const time = Date.parse(sample.observed_at);
    // Browser dates use milliseconds. Match the 45-second gap rule in incidents.py.
    if (time - previous > 45000) segments.push([]);
    segments.at(-1)!.push({
      // Scale time to the SVG width. SVG measures y downward, so 100% belongs at the top.
      x: (300 * (time - start)) / (end - start),
      y: 100 - value,
      title: sample.observed_at + ' · ' + value + '%',
    });
    previous = time;
  }
  return segments;
}
