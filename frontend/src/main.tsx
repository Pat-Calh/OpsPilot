import { IncidentReport } from './IncidentReport';
import { Simulator } from './Simulator';
import { Access, Users, api } from './Access';
import type { User } from './model';
import { Live, Investigation } from './Live';
import { useEffect, useState, useRef } from 'react';
import { createRoot } from 'react-dom/client';
import { type Dashboard, type Incident, nextAction, summarize } from './model';
import './style.css';

const timeLabel = (stamp: string) => stamp.slice(11, 19);
// One React app renders both modes. The server tells us which data is available.
function App({ user }: { user: User }) {
  const admin = user.role === 'admin';
  const tabs = admin
    ? (['Overview', 'Incidents', 'Audit log', 'Users'] as const)
    : (['Overview', 'Incidents'] as const);
  async function logout() {
    try {
      await api('logout', 'POST');
      window.location.reload();
    } catch {
      setError('Sign out failed. Check the connection and try again.');
    }
  }
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [view, setView] = useState<
    'Overview' | 'Incidents' | 'Audit log' | 'Users'
  >('Overview');

  // Keep the active request across renders without triggering a render when the reference changes.
  const pending = useRef<AbortController | null>(null);
  const [offline, setOffline] = useState(false);
  const [loading, setLoading] = useState(false);
  const lab = data?.mode === 'lab' ? data : null;
  async function load() {
    pending.current?.abort();
    const controller = new AbortController();
    // Only the newest request may update the screen. Older data could undo a recent action on screen.
    pending.current = controller;
    setLoading(true);
    try {
      const r = await fetch('/api/dashboard', {
        cache: 'no-store',
        signal: AbortSignal.any([
          controller.signal,
          AbortSignal.timeout(10000),
        ]),
      });
      if (r.status === 401) window.dispatchEvent(new Event('signed-out'));
      if (!r.ok) throw new Error();
      const result: Dashboard = await r.json();
      if (!controller.signal.aborted) {
        setData(result);
        setOffline(false);
      }
    } catch {
      // Keep the last successful snapshot visible when a request fails.
      if (!controller.signal.aborted) setOffline(true);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }
  useEffect(() => {
    void load();
    return () => pending.current?.abort();
  }, []);
  useEffect(() => {
    // Check for new exercises on other tabs and keep chart timestamps current.
    if (busy) return;
    const timer = setInterval(
      () => void load(),
      data?.mode === 'synthetic' ? 5000 : 15000,
    );
    return () => clearInterval(timer);
  }, [data?.mode, busy]);
  // Reload even on conflict because another operator may have acted first.
  async function transition(i: Incident) {
    const action = nextAction(i.status);
    if (!action || offline || busy) return;
    pending.current?.abort();
    setBusy(true);
    setError('');
    try {
      const r = await fetch('/api/incidents/' + i.id + '/transition', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-OpsPilot': '1' },
        body: JSON.stringify({ action }),
        signal: AbortSignal.timeout(10000),
      });
      if (!r.ok) throw new Error((await r.json()).detail || 'Update failed');
    } catch (e) {
      setError(String(e));
    } finally {
      await load();
      setBusy(false);
    }
  }
  async function simulate(path: string, body?: object) {
    pending.current?.abort();
    setBusy(true);
    setError('');
    try {
      await api(path, 'POST', body);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      await load();
      setBusy(false);
    }
  }
  const stats = data?.mode === 'synthetic' ? summarize(data) : null;
  // Overview and Incidents share the same cards and controls.
  const incidentList = data?.incidents.map((i) => (
    <article className="incident" key={i.id}>
      <div className="incidenttop">
        <span
          className={'status ' + (i.status === 'resolved' ? 'good' : 'warn')}
        >
          {i.status}
        </span>
        <span className="muted">INC-{String(i.id).padStart(4, '0')}</span>
      </div>
      <h3>{i.title}</h3>
      <p className="muted">
        {i.host} · {i.severity} severity
      </p>
      {/* Lab incidents carry measured evidence. The demo supplies a fixed runbook. */}
      {'evidence' in i ? (
        <Investigation
          incident={i}
          unavailable={offline || lab?.freshness !== 'fresh'}
        />
      ) : 'kind' in i && i.kind ? (
        <div className="runbook">
          <div className="eyebrow">
            SIMULATED · {i.recovered ? 'RECOVERED' : 'FAILURE ACTIVE'}
          </div>
          <p>{i.guidance}</p>
          <small>
            {i.recovered
              ? 'Baseline restored at ' +
                new Date(i.recovered).toLocaleTimeString()
              : 'Resolution unlocks after recovery.'}
          </small>
        </div>
      ) : (
        data.mode === 'synthetic' && (
          <div className="runbook">
            <div className="eyebrow">RUNBOOK GUIDANCE</div>
            <h4>{data.runbook.title}</h4>
            <p>{data.runbook.hypothesis}</p>
            <ol>
              {data.runbook.steps.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ol>
            <small>{data.runbook.mode}</small>
          </div>
        )
      )}
      <IncidentReport
        incident={i}
        offline={offline}
        freshness={lab?.freshness}
      />
      {/* Lab resolution also needs approval from the server. */}
      {user.role !== 'viewer' && nextAction(i.status) && (
        <button
          disabled={
            busy ||
            offline ||
            ('kind' in i &&
              !!i.kind &&
              !i.recovered &&
              i.status === 'acknowledged') ||
            ('can_resolve' in i &&
              i.status === 'acknowledged' &&
              !i.can_resolve)
          }
          className="primary"
          onClick={() => void transition(i)}
        >
          {nextAction(i.status) === 'acknowledge'
            ? 'Acknowledge incident'
            : 'Mark incident resolved'}
        </button>
      )}
      <p className="muted small">
        Updates the lab incident record only. No infrastructure changes are
        executed.
      </p>
    </article>
  ));
  const queue = incidentList?.length ? (
    incidentList
  ) : (
    <p className="muted">No incidents recorded.</p>
  );
  return (
    <div className="shell">
      <aside>
        <div className="brand">
          <span className="logo">◈</span> OpsPilot
          <span className="version">v0.2</span>
        </div>
        <div className="workspace">
          <span className="dot" /> Local lab
        </div>
        <nav>
          {tabs.map((v, n) => (
            <button
              key={v}
              className={view === v ? 'nav active' : 'nav'}
              onClick={() => setView(v)}
            >
              <span>{['▦', '◉', '≡', '♙'][n]}</span>
              {v}
            </button>
          ))}
        </nav>
        <div className="asidebottom">
          {lab
            ? 'Telemetry lab'
            : data
              ? 'Synthetic environment'
              : 'Local environment'}
          <br />
          <small>No production access</small>
        </div>
      </aside>
      <main>
        <div className="identity">
          <span>
            {user.username} · {user.role}
          </span>
          <button className="secondary" onClick={logout}>
            Sign out
          </button>
        </div>
        <header>
          <div>
            <div className="eyebrow">OPERATIONS / LOCAL LAB</div>
            <h1>{view}</h1>
          </div>
          <button
            className="secondary"
            disabled={busy || loading}
            onClick={() => {
              setError('');
              void load();
            }}
          >
            {loading ? 'Loading…' : '↻ Refresh'}
          </button>
        </header>
        {offline && (
          <div role="alert" className="error">
            Offline · {data ? 'Showing the last successful snapshot. ' : ''}
            {data?.mode === 'synthetic'
              ? 'Retrying every 5 seconds.'
              : 'Retrying every 15 seconds.'}
          </div>
        )}
        {lab ? (
          <div className="banner">
            {offline ? 'Last snapshot' : 'Live telemetry'} ·{' '}
            {timeLabel(lab.as_of)} UTC <span>Refresh every 15s</span>
          </div>
        ) : (
          data && (
            <div className="banner">
              <span className="dot" /> Demo mode{' '}
              <span>All host readings are simulated.</span>
            </div>
          )
        )}
        {error && (
          <div role="alert" className="error">
            {error}
          </div>
        )}
        {!data && !offline && <p>Loading lab data…</p>}
        {data && (
          <>
            {view === 'Overview' && (
              <>
                {data.mode === 'lab' ? (
                  <Live data={data} offline={offline} />
                ) : (
                  <>
                    <section className="stats">
                      {[
                        {
                          name: 'Monitored hosts',
                          value: stats?.hosts,
                          sub: 'Lab inventory',
                        },
                        {
                          name: 'Healthy hosts',
                          value: stats?.healthy,
                          sub: 'Simulated checks',
                        },
                        {
                          name: 'Active incidents',
                          value: stats?.active,
                          sub: 'Requires review',
                        },
                      ].map((s) => (
                        <div className="panel stat" key={s.name}>
                          <span>{s.name}</span>
                          <strong>{s.value}</strong>
                          <small>{s.sub}</small>
                        </div>
                      ))}
                    </section>
                    <Simulator
                      data={data}
                      admin={admin}
                      disabled={busy || offline}
                      run={simulate}
                    />
                    <section className="panel">
                      <div className="sectionhead">
                        <h2>Infrastructure health</h2>
                        <span className="muted">Snapshot</span>
                      </div>
                      <div className="tablewrap">
                        <table>
                          <thead>
                            <tr>
                              <th>Host</th>
                              <th>Status</th>
                              <th>CPU</th>
                              <th>Memory</th>
                              <th>Disk</th>
                            </tr>
                          </thead>
                          <tbody>
                            {data.hosts.map((h) => (
                              <tr key={h.name}>
                                <td>
                                  <b>{h.name}</b>
                                  <small>{h.role}</small>
                                </td>
                                <td>
                                  <span
                                    className={
                                      'status ' +
                                      (h.status === 'healthy' ? 'good' : 'warn')
                                    }
                                  >
                                    {h.status}
                                  </span>
                                </td>
                                {[h.cpu, h.memory, h.disk].map((v, n) =>
                                  v == null ? (
                                    <td key={n}>N/A</td>
                                  ) : (
                                    <td key={n}>
                                      <div className="meter">
                                        <div
                                          style={{
                                            width: v + '%',
                                            background:
                                              v > 80 ? '#f1a85c' : '#50c8ad',
                                          }}
                                        />
                                      </div>
                                      <small>{v}%</small>
                                    </td>
                                  ),
                                )}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </section>
                  </>
                )}
                <section className="panel">
                  <div className="sectionhead">
                    <h2>Incident queue</h2>
                    <button
                      className="secondary"
                      onClick={() => setView('Incidents')}
                    >
                      View incidents
                    </button>
                  </div>
                  {queue}
                </section>
              </>
            )}
            {view === 'Incidents' && (
              <section className="panel">{queue}</section>
            )}
            {/* Both modes return the latest 30 actions, newest first. */}
            {admin && view === 'Users' && <Users user={user} />}
            {admin && view === 'Audit log' && (
              <section className="panel">
                <h2>Incident activity</h2>
                {data.audit.length === 0 ? (
                  <p className="muted">
                    No activity yet. Acknowledge an incident to create an audit
                    entry.
                  </p>
                ) : (
                  <div className="tablewrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Action</th>
                          <th>Actor</th>
                          <th>Incident</th>
                          <th>Time</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.audit.map((e) => (
                          <tr key={e.id}>
                            <td>{e.action}</td>
                            <td>{e.actor ?? 'Legacy'}</td>
                            <td>
                              INC-{String(e.incident_id).padStart(4, '0')}
                            </td>
                            <td>{new Date(e.created_at).toLocaleString()}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            )}
          </>
        )}
      </main>
    </div>
  );
}
createRoot(document.getElementById('root')!).render(
  <Access>{(user) => <App user={user} />}</Access>,
);
