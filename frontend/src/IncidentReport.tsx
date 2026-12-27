import { useState } from 'react';
import type { LabIncident, SimIncident, Lab } from './model';
import { investigate, reportText } from './investigate';

export function IncidentReport({
  incident,
  offline,
  freshness,
}: {
  incident: LabIncident | SimIncident;
  offline: boolean;
  freshness?: Lab['freshness'];
}) {
  const [open, setOpen] = useState(false);
  const result = open ? investigate(incident, offline, freshness) : null;
  function download() {
    if (!result) return;
    const text = reportText(incident.title, result, new Date().toISOString());
    const url = URL.createObjectURL(
      new Blob([text], { type: 'text/plain;charset=utf-8' }),
    );
    const link = document.createElement('a');
    link.href = url;
    link.download =
      'OpsPilot-INC-' + String(incident.id).padStart(4, '0') + '.txt';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <div className="analysis">
      <button
        className="secondary"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {open ? 'Close investigation' : 'Investigate incident'}
      </button>
      {result && (
        <section className="runbook" aria-label="Incident investigation">
          <div className="eyebrow">{result.source} · Local rules</div>
          {result.sections.map((s) => (
            <div key={s.title}>
              <h4>{s.title}</h4>
              {s.lines.map((line, n) => (
                <div className="finding" key={n}>
                  {line}
                </div>
              ))}
            </div>
          ))}
          <p className="muted">Advisory only. No commands are executed.</p>
          <button className="secondary" onClick={download}>
            Download report
          </button>
        </section>
      )}
    </div>
  );
}
