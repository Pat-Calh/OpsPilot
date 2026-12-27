"""Pure CPU rule and transactional lab incident persistence."""
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

SECOND = 1_000_000
GAP = 45 * SECOND
SPACING = 10 * SECOND
# Separate opening and recovery thresholds prevent small fluctuations from toggling the alert.
HIGH = 90
LOW = 80
RULE = "sustained_cpu"
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
CHECKLIST = [
    "Confirm sustained CPU pressure using the captured observations.",
    "Review workload changes and CPU scheduling in the enrolled lab VM.",
    "Compare observed load with the expected workload and verify recovery.",
    "Escalate before changing any configuration; no remediation is executed.",
]


def iso(value):
    return (EPOCH + timedelta(microseconds=value)).isoformat() if value is not None else None


@dataclass(frozen=True)
class Reading:
    observed: int
    cpu: float


@dataclass(frozen=True)
class RuleState:
    # These tuples hold readings that count toward the next trigger or recovery.
    high: tuple[Reading, ...] = ()
    low: tuple[Reading, ...] = ()


@dataclass(frozen=True)
class Decision:
    state: RuleState
    opened: tuple[Reading, ...] = ()
    recovered: tuple[Reading, ...] = ()
    revoked: str | None = None


# Rapid repeats cannot count twice. A disqualifying reading still resets the streak in evaluate().
def append_spaced(streak, reading):
    if not streak or reading.observed - streak[-1].observed >= SPACING:
        return (*streak, reading)
    return streak


def evaluate(state, reading, previous, *, active, recovered):
    """No storage or clock access; input already validated and strictly ordered."""
    gap = previous is not None and reading.observed - previous > GAP
    if gap:
        state = RuleState()
    # With no active incident, three qualifying high readings open one.
    if not active:
        high = append_spaced(state.high, reading) if reading.cpu >= HIGH else ()
        if len(high) == 3:
            return Decision(RuleState(), opened=high)
        return Decision(RuleState(high=high))

    # An active incident needs manual resolution. A gap or CPU rebound cancels recovery.
    revoked = ("gap" if gap else "cpu") if recovered and (gap or reading.cpu >= LOW) else None
    if recovered and not revoked:
        return Decision(RuleState())
    low = append_spaced(state.low, reading) if reading.cpu < LOW else ()
    if len(low) == 3:
        return Decision(RuleState(), recovered=low, revoked=revoked)
    return Decision(RuleState(low=low), revoked=revoked)


# Save partial streaks as timestamp/value pairs so they survive a restart.
def encode_streak(streak):
    return json.dumps([[r.observed, r.cpu] for r in streak], separators=(",", ":"))


def decode_streak(value):
    return tuple(Reading(*r) for r in json.loads(value))


def evidence(streak, threshold, comparison):
    # Own copies; no dependency on the raw-sample retention window.
    return {"threshold_pct": threshold, "comparison": comparison,
            "readings": [{"observed_at": iso(r.observed), "cpu_pct": r.cpu} for r in streak]}


def audit(db, incident_id, action, now, details=None, actor="CPU engine"):
    db.execute("INSERT INTO audit(incident_id,action,created,details,actor) VALUES(?,?,?,?,?)",
               (incident_id, action, now, json.dumps(details or {}, separators=(",", ":")), actor))


def apply_rule(db, host, reading, previous, now):
    """Must run inside the same BEGIN IMMEDIATE transaction as sample insertion."""
    state_row = db.execute("SELECT high,low FROM rule_state WHERE host=?", (host,)).fetchone()
    state = RuleState(*(decode_streak(x) for x in state_row)) if state_row else RuleState()
    active = db.execute("""SELECT id,recovered_at FROM incidents
        WHERE host=? AND rule=? AND status!='resolved'""", (host, RULE)).fetchone()
    decision = evaluate(state, reading, previous, active=active is not None,
                        recovered=active is not None and active["recovered_at"] is not None)
    if decision.opened:
        opening = evidence(decision.opened, HIGH, ">=")
        cursor = db.execute("""INSERT INTO incidents(host,rule,status,created,opening)
            VALUES(?,?,'open',?,?)""", (host, RULE, now, json.dumps(opening)))
        audit(db, cursor.lastrowid, "opened", now, opening)
    if decision.revoked:
        db.execute("UPDATE incidents SET recovered_at=NULL,recovery=NULL WHERE id=?", (active["id"],))
        audit(db, active["id"], "recovery_revoked", now, {"reason": decision.revoked})
    if decision.recovered:
        recovery = evidence(decision.recovered, LOW, "<")
        db.execute("UPDATE incidents SET recovered_at=?,recovery=? WHERE id=?",
                   (reading.observed, json.dumps(recovery), active["id"]))
        audit(db, active["id"], "recovered", now, recovery)
    db.execute("""INSERT INTO rule_state(host,high,low) VALUES(?,?,?)
        ON CONFLICT(host) DO UPDATE SET high=excluded.high,low=excluded.low""",
               (host, encode_streak(decision.state.high), encode_streak(decision.state.low)))


# Recompute on each read so a stopped collector becomes stale without sending another sample.
def freshness(observed, now):
    if observed is None:
        return "unknown"
    # A large forward skew after a server clock correction must not permit resolution.
    return "fresh" if -5 * SECOND <= now - observed <= GAP else "stale"


def last_observed(db, host):
    row = db.execute("SELECT observed FROM watermark WHERE host=?", (host,)).fetchone()
    return row[0] if row else None


class IncidentConflict(Exception):
    pass


class IncidentMissing(Exception):
    pass


# Recheck the action here because the browser may have an older snapshot.
def transition(db, host, incident_id, action, now, actor):
    incident = db.execute("SELECT * FROM incidents WHERE id=? AND host=?", (incident_id, host)).fetchone()
    if incident is None:
        raise IncidentMissing
    if action == "acknowledge" and incident["status"] == "open":
        status = "acknowledged"
    elif (action == "resolve" and incident["status"] == "acknowledged"
          and incident["recovered_at"] is not None
          and freshness(last_observed(db, host), now) == "fresh"):
        status = "resolved"
    else:
        raise IncidentConflict
    db.execute("UPDATE incidents SET status=?,resolved_at=? WHERE id=?",
               (status, now if status == "resolved" else None, incident_id))
    audit(db, incident_id, action, now, actor=actor)
    if status == "resolved":
        db.execute("DELETE FROM rule_state WHERE host=?", (host,))
    return {"id": incident_id, "status": status}


# Combine the last observation time, saved evidence and recent activity for the operator.
def snapshot(db, host, now):
    observed = last_observed(db, host)
    current = freshness(observed, now)
    incidents = []
    for row in db.execute("SELECT * FROM incidents WHERE host=? ORDER BY id DESC", (host,)):
        incidents.append({
            "id": row["id"], "host": host, "title": "Sustained CPU pressure", "severity": "high",
            "rule": row["rule"], "status": row["status"], "created_at": iso(row["created"]),
            "resolved_at": iso(row["resolved_at"]), "recovered_at": iso(row["recovered_at"]),
            "recovered": row["recovered_at"] is not None and (row["status"] == "resolved" or current == "fresh"),
            # Recovery alone is insufficient. The incident must be acknowledged and the host fresh.
            "can_resolve": row["status"] == "acknowledged" and row["recovered_at"] is not None and current == "fresh",
            "evidence": json.loads(row["opening"]),
            "recovery_evidence": json.loads(row["recovery"]) if row["recovery"] else None,
            "checklist": CHECKLIST.copy(),
        })
    audit_rows = db.execute("""SELECT a.* FROM audit a JOIN incidents i ON i.id=a.incident_id
        WHERE i.host=? ORDER BY a.id DESC LIMIT 30""", (host,))
    history = [{"actor": row["actor"], "id": row["id"], "incident_id": row["incident_id"], "action": row["action"],
                "created_at": iso(row["created"]), "details": json.loads(row["details"])}
               for row in audit_rows]
    return {"mode": "lab", "host_id": host, "last_sample_at": iso(observed), "freshness": current,
            "incidents": incidents, "audit": history}
