import { Chart, metrics } from './Live';
import type { Synthetic } from './model';

export function Simulator({
  data,
  admin,
  disabled,
  run,
}: {
  data: Synthetic;
  admin: boolean;
  disabled: boolean;
  run: (path: string, body?: object) => Promise<void>;
}) {
  const { chart } = data;
  const active = chart.latest && !chart.latest.recovered ? chart.latest : null;
  return (
    <>
      {admin && (
        <section className="panel access simulation">
          <div className="sectionhead">
            <h2>Incident simulator</h2>
            <span className="eyebrow">ADMIN ONLY</span>
          </div>
          {active ? (
            <div className="sectionhead">
              <p>
                {active.title} · {active.host}
                <br />
                <small>
                  Automatic recovery at{' '}
                  {new Date(active.deadline).toLocaleTimeString()}
                </small>
              </p>
              <button
                className="primary"
                disabled={disabled}
                onClick={() =>
                  void run('simulations/' + active.id + '/recover')
                }
              >
                Recover now
              </button>
            </div>
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const fields = new FormData(e.currentTarget);
                void run('simulations', {
                  host: fields.get('host'),
                  kind: fields.get('kind'),
                  duration: Number(fields.get('duration')),
                });
              }}
            >
              <label>
                Target host
                <select name="host">
                  {data.hosts.map((h) => (
                    <option key={h.name}>{h.name}</option>
                  ))}
                </select>
              </label>
              <label>
                Failure
                <select name="kind">
                  <option value="cpu">CPU overload</option>
                  <option value="memory">Memory exhaustion</option>
                  <option value="disk">Disk pressure</option>
                  <option value="outage">Service outage</option>
                </select>
              </label>
              <label>
                Recover after
                <select name="duration" defaultValue="60">
                  {[30, 60, 120].map((n) => (
                    <option key={n} value={n}>
                      {n} seconds
                    </option>
                  ))}
                </select>
              </label>
              <button className="primary" disabled={disabled}>
                Start simulation
              </button>
            </form>
          )}
          <small>
            Runs on demo data only. Recovery restores baseline readings. Resolve
            the incident manually.
          </small>
        </section>
      )}
      <div className="sectionhead range">
        <h2>
          {chart.host} ·{' '}
          {active ? active.title : chart.latest ? 'Recovered' : 'Baseline'}
        </h2>
        <small>Latest exercise · 5 min · UTC · Refresh every 5s</small>
      </div>
      <div className="charts">
        {metrics.map(([metric, label, color]) => (
          <Chart key={metric} data={chart} {...{ metric, label, color }} />
        ))}
      </div>
      <p className="muted legend">
        Simulated readings · 0–100% · Dashed line at 90% CPU · Gaps indicate an
        outage.
      </p>
    </>
  );
}
