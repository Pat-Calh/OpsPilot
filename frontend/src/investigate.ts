import type { LabIncident, SimIncident, Lab } from './model';

// These are static suggestions. Nothing in the dashboard runs a shell command.
const guides = {
  cpu: {
    hypothesis:
      'A burst of work or excess concurrency could have saturated CPU.',
    check:
      'Compare the busy interval with job starts and deployment times. Look for a persistent run queue.',
    command: 'vmstat 1 5',
    remedy:
      'If a workload change explains the spike, propose lowering concurrency and verify CPU and latency afterward.',
  },
  memory: {
    hypothesis:
      'A growing cache or a workload retaining allocations could have reduced available memory.',
    check:
      'Compare available memory and swap use before and after the workload subsides.',
    command: 'free -h',
    remedy:
      'If cache growth is confirmed, review its limit with the service owner and verify memory stabilizes.',
  },
  disk: {
    hypothesis:
      'Accumulated logs or temporary files could have consumed filesystem capacity.',
    check:
      'Check the affected mount for both block and inode exhaustion. Review retention before deleting anything.',
    command: 'df -h /\ndf -i /',
    remedy:
      'If retained logs explain the growth, propose rotation or archival and verify free space afterward.',
  },
  outage: {
    hypothesis:
      'The service may have stopped responding, or the monitoring path may have failed.',
    check:
      'Compare failed units with an independent health check. A gap in readings alone cannot identify the failing component.',
    command: 'systemctl --failed --no-pager',
    remedy:
      'Escalate confirmed service failures to the owner. Verify service health and reporting independently after recovery.',
  },
  database: {
    hypothesis:
      'Slow queries or long transactions may have occupied the available database connections.',
    check:
      'Compare pool wait time with active transactions and the configured connection limit. Socket counts alone cannot prove saturation.',
    command: 'ss -s',
    remedy:
      'If long transactions are confirmed, review query changes with the database owner before increasing pool limits.',
  },
  unknown: {
    hypothesis: 'The record is insufficient to identify a likely cause.',
    check:
      'Confirm the incident type and obtain timestamped observations before choosing a runbook.',
    command: '',
    remedy:
      'Escalate with the available evidence. Avoid changes until the failure is understood.',
  },
};

type Kind = keyof typeof guides;
function classify(i: SimIncident | LabIncident): Kind {
  if ('evidence' in i) return 'cpu';
  if (
    i.kind === 'cpu' ||
    i.kind === 'memory' ||
    i.kind === 'disk' ||
    i.kind === 'outage'
  )
    return i.kind;
  return i.kind === null && i.title === 'Database connection pressure'
    ? 'database'
    : 'unknown';
}

// Only use the selected incident. A later exercise may have replaced its chart.
export function investigate(
  i: SimIncident | LabIncident,
  offline: boolean,
  freshness?: Lab['freshness'],
) {
  const kind = classify(i);
  const facts = [
    `INC-${String(i.id).padStart(4, '0')} · ${i.host} · ${i.severity} severity · ${i.status}`,
    `Opened ${i.created_at}`,
  ];
  let confidence =
    'Low · No measured root cause. Treat the hypothesis as a starting point.';
  let source = 'Seeded demo';
  if ('evidence' in i) {
    source = 'Lab CPU rule';
    for (const [label, e] of [
      ['Trigger', i.evidence],
      ['Recovery history', i.recovery_evidence],
    ] as const) {
      if (!e) continue;
      facts.push(`${label} · CPU ${e.comparison} ${e.threshold_pct}%`);
      for (const r of e.readings)
        facts.push(`${r.observed_at} · ${r.cpu_pct}% CPU`);
    }
    if (i.evidence.readings.length)
      confidence =
        'CPU pressure is documented. Confidence in the underlying cause is low because samples contain no workload details.';
    facts.push(
      i.status === 'resolved'
        ? 'Recovery recorded before resolution.'
        : offline || freshness !== 'fresh'
          ? 'Current recovery unverified. Check the reporting connection.'
          : i.recovered
            ? 'Recovery verified at last refresh.'
            : 'Recovery criteria pending at last refresh.',
    );
  } else if (i.kind) {
    source = 'Synthetic exercise';
    facts.push(
      `Configured failure · ${i.title} · ${i.started}`,
      i.recovered
        ? 'Baseline restored ' + i.recovered
        : 'Scheduled recovery ' + i.deadline,
    );
    confidence =
      'The configured scenario is known. Its real-world cause is hypothetical.';
  } else facts.push(i.title + ' · No captured telemetry attached.');
  if (offline)
    facts.unshift(
      'Offline · Last saved browser snapshot. Status may have changed.',
    );
  const guide = guides[kind];
  return {
    kind,
    source,
    sections: [
      { title: 'Evidence', lines: facts },
      { title: 'Working hypothesis', lines: [guide.hypothesis, confidence] },
      { title: 'How to check', lines: [guide.check] },
      ...(guide.command
        ? [
            {
              title: 'Linux reference · approved lab only',
              lines: [guide.command],
            },
          ]
        : []),
      { title: 'Suggested response', lines: [guide.remedy] },
    ],
  };
}

export function reportText(
  title: string,
  result: ReturnType<typeof investigate>,
  generated: string,
) {
  return [
    'OpsPilot · ' + title,
    result.source + ' · Local rules · ' + generated,
    ...result.sections.map((s) => [s.title, ...s.lines].join('\n')),
    'Advisory only. No commands were executed.',
  ].join('\n\n');
}
