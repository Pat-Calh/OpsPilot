import {
  series,
  type Lab,
  type ChartData,
  type LabIncident,
  type Evidence,
  type Metric,
} from './model';

// Map API fields to chart labels and colors.
export const metrics = [
  ['cpu_pct', 'CPU', '#69dfc1'],
  ['memory_pct', 'Memory', '#88baff'],
  ['disk_pct', 'Disk', '#c2a3ff'],
] as const;
// Keep charts and evidence in the same UTC time zone as the lab API.
const time = (stamp: string) => stamp.slice(11, 19);
const timestamp = (stamp: string) =>
  stamp.slice(0, 10) + ' ' + time(stamp) + ' UTC';

export function Chart({
  data,
  metric,
  label,
  color,
}: {
  data: ChartData;
  metric: Metric;
  label: string;
  color: string;
}) {
  const segments = series(data, metric);
  // Never substitute an older value if the newest reading is missing.
  const last = data.samples.at(-1)?.[metric];
  return (
    <section className="panel chart">
      <div className="sectionhead">
        <h2>{label}</h2>
        <strong style={{ color }}>
          {last == null ? 'N/A' : Number(last.toFixed(2)) + '%'}
        </strong>
      </div>
      <div className="plot">
        <svg
          viewBox="0 -5 300 110"
          preserveAspectRatio="none"
          role="img"
          aria-label={label + ' usage, 0 to 100 percent'}
        >
          {[0, 25, 50, 75, 100].map((y) => (
            <path key={y} d={'M0 ' + y + ' H300'} stroke="#324354" />
          ))}
          {/* At 90% CPU the SVG y coordinate is 10. This guide mirrors the opening threshold. */}
          {metric === 'cpu_pct' && (
            <path d="M0 10 H300" stroke="#ffb578" strokeDasharray="4 4">
              <title>90% CPU threshold</title>
            </path>
          )}
          {/* Draw sections separately so gaps stay visible. */}
          {segments.map((points, i) => (
            <g key={i} fill={color}>
              <polygon
                opacity=".10"
                points={
                  points[0].x +
                  ',100 ' +
                  points.map((p) => p.x + ',' + p.y).join(' ') +
                  ' ' +
                  points.at(-1)!.x +
                  ',100'
                }
              />
              <polyline
                fill="none"
                stroke={color}
                strokeWidth="2"
                vectorEffect="non-scaling-stroke"
                points={points.map((p) => p.x + ',' + p.y).join(' ')}
              />
              {points.map((p, j) => (
                <circle
                  key={j}
                  cx={p.x}
                  cy={p.y}
                  r={points.length === 1 || j === points.length - 1 ? 3 : 1.6}
                >
                  <title>{p.title}</title>
                </circle>
              ))}
            </g>
          ))}
        </svg>
        {!segments.length && <small>No readings</small>}
      </div>
      <div className="sectionhead">
        <small>{time(data.window_start)}</small>
        <small>{time(data.as_of)}</small>
      </div>
    </section>
  );
}
export function Live({ data, offline }: { data: Lab; offline: boolean }) {
  // Offline describes the browser connection. Stale describes a host that stopped reporting.
  const fresh = offline ? 'offline' : data.freshness;
  return (
    <>
      <section className="panel host">
        <div>
          <div className="eyebrow">LAB HOST</div>
          <h2>
            {data.host_id}{' '}
            <span className={'status ' + (fresh === 'fresh' ? 'good' : 'warn')}>
              {fresh}
            </span>
          </h2>
          <small>
            Last sample ·{' '}
            {data.last_sample_at
              ? timestamp(data.last_sample_at)
              : 'Awaiting first sample'}
          </small>
        </div>
        <div>
          <div className="eyebrow">ACTIVE INCIDENTS</div>
          <strong>
            {data.incidents.filter((i) => i.status !== 'resolved').length}
          </strong>
        </div>
      </section>
      <div className="sectionhead range">
        <h2>Resource usage</h2>
        <small>15 min · UTC · 0–100%</small>
      </div>
      <div className="charts">
        {metrics.map(([metric, label, color]) => (
          <Chart key={metric} {...{ data, metric, label, color }} />
        ))}
      </div>
      <p className="muted legend">
        Last observed values · Dashed line at 90% CPU · Gaps over 45s indicate
        interrupted reporting.
      </p>
    </>
  );
}
// These observations stay with the incident after the chart window moves on.
function Readings({ title, e }: { title: string; e: Evidence }) {
  return (
    <div>
      <h4>
        {title} · CPU {e.comparison} {e.threshold_pct}%
      </h4>
      {e.readings.map((r) => (
        <div className="sectionhead reading" key={r.observed_at}>
          <time dateTime={r.observed_at}>{timestamp(r.observed_at)}</time>
          <b>{r.cpu_pct}%</b>
        </div>
      ))}
    </div>
  );
}
// Keep past evidence visible even when a stale or offline snapshot cannot confirm recovery.
export function Investigation({
  incident: i,
  unavailable,
}: {
  incident: LabIncident;
  unavailable: boolean;
}) {
  return (
    <>
      <span
        className={'status ' + (i.recovered && !unavailable ? 'good' : 'warn')}
      >
        {i.status === 'resolved'
          ? 'Recovered before resolution'
          : unavailable
            ? 'Recovery unverified'
            : i.recovered
              ? 'Recovered'
              : 'Awaiting recovery'}
      </span>
      {!i.recovered && !unavailable && (
        <p className="muted">
          Recovery requires three CPU readings below 80%, spaced 10–45 seconds
          apart.
        </p>
      )}
      <div className="evidence">
        <Readings title="Trigger" e={i.evidence} />
        {i.recovery_evidence && (
          <Readings
            title={unavailable ? 'Previous recovery' : 'Recovery'}
            e={i.recovery_evidence}
          />
        )}
      </div>
      <details className="runbook">
        <summary>Investigation checklist</summary>
        <ol>
          {i.checklist.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      </details>
    </>
  );
}
