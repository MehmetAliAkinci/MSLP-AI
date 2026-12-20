"""Durable goals, experiments, findings and model calls in one SQLite file. Not model training."""
import json
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS goals(id INTEGER PRIMARY KEY, created TEXT, updated TEXT, state TEXT, due REAL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, goal_id INTEGER, utc TEXT, kind TEXT, source TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS experiments(id INTEGER PRIMARY KEY, goal_id INTEGER, tool TEXT, quantity TEXT, status TEXT,
  started TEXT, finished TEXT, config TEXT, dataset TEXT, location TEXT, duration_s REAL, resources TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS findings(id INTEGER PRIMARY KEY, utc TEXT, kind TEXT, quantity TEXT, profile TEXT, statement TEXT,
  validated INTEGER, conditions TEXT, evidence TEXT, experiment_id INTEGER);
CREATE TABLE IF NOT EXISTS model_calls(id INTEGER PRIMARY KEY, utc TEXT, goal_id INTEGER, task TEXT, provider TEXT, location TEXT,
  ok INTEGER, latency_s REAL, detail TEXT);
CREATE TABLE IF NOT EXISTS final_tests(id INTEGER PRIMARY KEY, quantity TEXT, source TEXT, first REAL, last REAL, experiment_id INTEGER);
CREATE TABLE IF NOT EXISTS estimator_trials(
  context TEXT, solution TEXT, first REAL, last REAL, verdict TEXT, experiment_id INTEGER,
  PRIMARY KEY(context, solution, first, last));
"""


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def dump(value):
    return json.dumps(value, default=str, separators=(",", ":"))


class Store:
    """Used by one thread. Every write is its own transaction, so a crash leaves the last complete step."""

    def __init__(self, path):
        self.db = sqlite3.connect(str(path), timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        # Work that was running when the process ended never counts as a result.
        with self.db:
            self.interrupted = [r[0] for r in self.db.execute("SELECT id FROM experiments WHERE status='RUNNING'")]
            self.db.execute("UPDATE experiments SET status='INTERRUPTED', finished=? WHERE status='RUNNING'", (utc(),))

    def close(self):
        self.db.close()

    def _insert(self, table, **row):
        with self.db:
            return self.db.execute(f"INSERT INTO {table}({','.join(row)}) VALUES({','.join('?' * len(row))})",
                                   [v if isinstance(v, (str, int, float, type(None))) else dump(v) for v in row.values()]).lastrowid

    # ---------- goals ----------
    def add_goal(self, goal):
        now = utc()
        goal.update(created=now, updated=now)
        goal["id"] = self._insert("goals", created=now, updated=now, state=goal["state"], due=goal["due"], payload="{}")
        self.save(goal)
        return goal

    def save(self, goal):
        goal["updated"] = utc()
        with self.db:
            self.db.execute("UPDATE goals SET updated=?,state=?,due=?,payload=? WHERE id=?",
                            (goal["updated"], goal["state"], goal["due"], dump(goal), goal["id"]))

    def goals(self, limit=50):
        return [json.loads(r[0]) for r in self.db.execute("SELECT payload FROM goals ORDER BY id DESC LIMIT ?", (limit,))]

    def goal(self, goal_id):
        row = self.db.execute("SELECT payload FROM goals WHERE id=?", (goal_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def event(self, goal_id, kind, source, detail):
        return self._insert("events", goal_id=goal_id, utc=utc(), kind=kind, source=source, detail=detail)

    def events(self, goal_id=None, limit=30):
        where, args = ("WHERE goal_id=?", [goal_id]) if goal_id else ("", [])
        return [dict(r) for r in self.db.execute(f"SELECT * FROM events {where} ORDER BY id DESC LIMIT ?", [*args, limit])]

    # ---------- experiments ----------
    def begin(self, goal_id, tool, quantity, config):
        return self._insert("experiments", goal_id=goal_id, tool=tool, quantity=quantity, status="RUNNING", started=utc(), config=config)

    def finish(self, experiment_id, status, **fields):
        fields.update(status=status, finished=utc())
        with self.db:
            self.db.execute(f"UPDATE experiments SET {','.join(k + '=?' for k in fields)} WHERE id=?",
                            [v if isinstance(v, (str, int, float, type(None))) else dump(v) for v in fields.values()] + [experiment_id])

    def experiment(self, experiment_id):
        row = self.db.execute("SELECT * FROM experiments WHERE id=?", (experiment_id,)).fetchone()
        if not row:
            return None
        return {k: json.loads(row[k]) if k in ("config", "result", "resources") and row[k] else row[k] for k in row.keys()}

    def experiments(self, limit=15, **where):
        clause = " AND ".join(f"{k}=?" for k in where) or "1"
        rows = self.db.execute(f"SELECT id FROM experiments WHERE {clause} ORDER BY id DESC LIMIT ?", [*where.values(), limit])
        return [self.experiment(r[0]) for r in rows.fetchall()]

    # ---------- engineering memory ----------
    def remember(self, kind, quantity, profile, statement, validated, conditions, evidence, experiment_id=None):
        """Store a finding once. The same statement for the same hardware is refreshed, not repeated."""
        profile = dump(profile)
        with self.db:
            self.db.execute("DELETE FROM findings WHERE kind=? AND quantity IS ? AND profile=? AND statement=? "
                            "AND json_extract(conditions,'$.source') IS ?",
                            (kind, quantity, profile, statement, conditions.get("source")))
        return self._insert("findings", utc=utc(), kind=kind, quantity=quantity, profile=profile, statement=statement,
                            validated=int(validated), conditions=conditions, evidence=evidence, experiment_id=experiment_id)

    def withdraw(self, quantity, profile, solution, conditions=None):
        """A later test did not confirm this solution, so it is no longer offered as a tested result."""
        with self.db:
            sql = ("UPDATE findings SET validated=0, kind='withdrawn' WHERE kind='solution' AND quantity=? AND profile=? "
                   "AND json_extract(evidence,'$.solution')=?")
            args = [quantity, dump(profile), solution]
            if conditions is not None:
                sql += " AND json_extract(conditions,'$.source')=? AND json_extract(conditions,'$.horizon_s')=?"
                args.extend([conditions["source"], conditions["horizon_s"]])
            self.db.execute(sql, args)

    @staticmethod
    def trial_context(quantity, profile, source, horizon):
        return json.dumps([1, quantity, profile, source, float(horizon)], sort_keys=True)

    def record_trial(self, quantity, outcome, experiment):
        key = self.trial_context(quantity, outcome["profile"], outcome["source"], outcome["horizon_s"])
        first, last = outcome["period"]
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO estimator_trials VALUES(?,?,?,?,?,?)",
                            (key, outcome["winner"], first, last, outcome["verdict"], experiment))

    def preferences(self, quantity, profile, source, horizon, before):
        """Only completed, earlier tests. Overlapping windows cannot earn a second vote."""
        key = self.trial_context(quantity, profile, source, horizon)
        scores = {}
        for row in self.db.execute("SELECT * FROM estimator_trials WHERE context=? AND last<? ORDER BY last,first",
                                   (key, before)):
            entry = scores.setdefault(row["solution"], dict(score=.5, trials=0))
            if row["first"] <= entry.get("last", float("-inf")):
                continue
            reward = {"IMPROVED": 1., "REGRESSION": 0.}.get(row["verdict"])
            if reward is not None:
                entry["score"] += .2 * (reward - entry["score"])
            entry.update(last=row["last"], trials=entry["trials"] + 1,
                         experiment=row["experiment_id"], verdict=row["verdict"])
        return scores

    def recall(self, quantity=None, profile=None, kind=None, limit=20):
        """Findings with a note on whether they still apply to this hardware profile."""
        out = []
        for r in self.db.execute("SELECT * FROM findings ORDER BY id DESC"):
            if (quantity and r["quantity"] not in (quantity, None)) or (kind and r["kind"] != kind):
                continue
            item = {**dict(r), "validated": bool(r["validated"]), "profile": json.loads(r["profile"]),
                    "conditions": json.loads(r["conditions"] or "{}"), "evidence": json.loads(r["evidence"] or "{}")}
            item["applies"] = profile is None or item["profile"] is None or item["profile"] == json.loads(dump(profile))
            out.append(item)
            if len(out) >= limit:
                break
        return out

    def final_used_until(self, quantity, source):
        return self.db.execute("SELECT MAX(last) FROM final_tests WHERE quantity=? AND source=?", (quantity, source)).fetchone()[0]

    def use_final(self, quantity, source, period, experiment_id):
        self._insert("final_tests", quantity=quantity, source=source, first=period[0], last=period[1], experiment_id=experiment_id)

    # ---------- model use ----------
    def model_call(self, goal_id, task, provider, location, ok, latency_s, detail):
        self._insert("model_calls", utc=utc(), goal_id=goal_id, task=task, provider=provider, location=location, ok=int(ok),
                     latency_s=round(latency_s, 2), detail=detail[:400])

    def model_calls(self, limit=12):
        return [dict(r) for r in self.db.execute("SELECT * FROM model_calls ORDER BY id DESC LIMIT ?", (limit,))]

    def latency(self, provider, task):
        """Mean of the last five successful calls, or None."""
        return self.db.execute("SELECT AVG(latency_s) FROM (SELECT latency_s FROM model_calls WHERE provider=? AND task=? AND ok=1 "
                               "ORDER BY id DESC LIMIT 5)", (provider, task)).fetchone()[0]
