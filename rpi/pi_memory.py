"""Local experiment memory (SQLite). A log of past diagnostics, not model training.

Rows are always labelled as recorded history. Camera images are never stored.
"""
import json
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
  id INTEGER PRIMARY KEY, utc TEXT NOT NULL, run_id TEXT, goal TEXT, intent TEXT,
  intent_source TEXT, raw_model_proposal TEXT, plan TEXT, inventory TEXT, board TEXT,
  outcome TEXT, failure_reason TEXT, answer TEXT, duration_s REAL, resources TEXT, decisions TEXT);
CREATE TABLE IF NOT EXISTS actions (
  id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL REFERENCES requests(id), utc TEXT NOT NULL,
  tool TEXT, selection_source TEXT, raw_model_proposal TEXT, validation TEXT, outcome TEXT,
  failure_reason TEXT, measurement TEXT, duration_s REAL, resources TEXT);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY, utc TEXT NOT NULL, run_id TEXT, kind TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS investigations (
  id INTEGER PRIMARY KEY, utc TEXT NOT NULL, question TEXT, problem TEXT, outcome TEXT, record TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS environment_looks (
  id INTEGER PRIMARY KEY, utc TEXT NOT NULL, environment_id INTEGER, outcome TEXT, fingerprint TEXT NOT NULL, record TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS interpretations (key TEXT PRIMARY KEY, reply TEXT NOT NULL);
"""


def _json(value):
    return None if value is None else json.dumps(value, default=str, separators=(",", ":"))


class Memory:
    def __init__(self, path):
        self.path = str(path)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.lock, self.db:
            self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def _insert(self, table, row):
        keys = list(row)
        with self.lock, self.db:
            cur = self.db.execute(f"INSERT INTO {table} ({','.join(keys)}) VALUES ({','.join('?' * len(keys))})",
                                  [row[k] if isinstance(row[k], (str, int, float, type(None))) else _json(row[k])
                                   for k in keys])
        return cur.lastrowid

    def start_request(self, utc, run_id, goal):
        return self._insert("requests", {"utc": utc, "run_id": run_id, "goal": goal, "outcome": "RUNNING"})

    def finish_request(self, request_id, **fields):
        allowed = {"intent", "intent_source", "raw_model_proposal", "plan", "inventory", "board",
                   "outcome", "failure_reason", "answer", "duration_s", "resources", "decisions"}
        assert set(fields) <= allowed, set(fields) - allowed
        values = [v if isinstance(v, (str, int, float, type(None))) else _json(v) for v in fields.values()]
        with self.lock, self.db:
            self.db.execute(f"UPDATE requests SET {','.join(k + '=?' for k in fields)} WHERE id=?",
                            [*values, request_id])

    def log_action(self, request_id, **row):
        return self._insert("actions", {"request_id": request_id, **row})

    def log_event(self, utc, run_id, kind, detail):
        return self._insert("events", {"utc": utc, "run_id": run_id, "kind": kind, "detail": detail})

    def log_investigation(self, log):
        """Full record: hypotheses, evidence, decisions and rejected proposals. Never read back as evidence."""
        return self._insert("investigations", {k: log[k] for k in ("utc", "question", "problem", "outcome")} | {"record": log})

    def log_environment(self, log):
        return self._insert("environment_looks", {k: log[k] for k in ("utc", "environment_id", "outcome", "fingerprint")} |
                            {"record": {k: v for k, v in log.items() if k != "fingerprint"}})

    def new_environment_id(self):
        with self.lock:
            return (self.db.execute("SELECT MAX(environment_id) FROM environment_looks").fetchone()[0] or 0) + 1

    def latest_environments(self, limit=50):
        """The ten newest looks at each environment, because the last one may lack a picture. Recorded history only."""
        with self.lock:
            rows = self.db.execute(
                "SELECT * FROM (SELECT id AS record_id, environment_id, utc, fingerprint, COUNT(*) OVER (PARTITION BY environment_id) "
                "AS visits, ROW_NUMBER() OVER (PARTITION BY environment_id ORDER BY id DESC) AS age, MAX(id) OVER (PARTITION BY "
                "environment_id) AS newest FROM environment_looks WHERE environment_id IS NOT NULL) WHERE age<=10 "
                "ORDER BY newest DESC, age LIMIT ?", (limit * 10,)).fetchall()
        return [{**dict(r), "fingerprint": json.loads(r["fingerprint"])} for r in rows]

    def environment_history(self, limit=10):
        with self.lock:
            rows = self.db.execute("SELECT id, utc, environment_id, record FROM environment_looks ORDER BY id DESC LIMIT ?",
                                   (limit,)).fetchall()
        out = []
        for r in rows:
            record = json.loads(r["record"])
            out.append({"id": r["id"], "utc": r["utc"], "environment_id": r["environment_id"], "place": record.get("place"),
                        "texts": [o["value"] + (" (uncertain)" if o.get("uncertain") else "")
                                  for o in record["observations"] if o["kind"] == "text"],
                        "networks": sum(o["kind"] == "network" for o in record["observations"]),
                        "changes": record.get("changes", []),
                        "verdict": (record.get("comparison") or {}).get("verdict"),
                        "confidence": (record.get("comparison") or {}).get("confidence")})
        return out

    def interpretation(self, key):
        with self.lock:
            row = self.db.execute("SELECT reply FROM interpretations WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def save_interpretation(self, key, reply):
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO interpretations VALUES (?,?)", (key, reply))

    def previous_board(self, before_id):
        """Most recent earlier request whose stored board holds at least one valid live measurement."""
        with self.lock:
            rows = self.db.execute("SELECT id, utc, board, inventory FROM requests WHERE id<? AND board IS NOT NULL "
                                   "ORDER BY id DESC LIMIT 50", (before_id,)).fetchall()
        for row in rows:
            board = json.loads(row["board"])
            if any(s.get("valid") for s in board.values()):
                return {"request_id": row["id"], "utc": row["utc"], "board": board,
                        "inventory": json.loads(row["inventory"]) if row["inventory"] else None}
        return None

    def history(self, limit=20):
        with self.lock:
            rows = self.db.execute("SELECT id, utc, goal, intent, intent_source, outcome, duration_s, "
                                   "(SELECT COUNT(*) FROM actions a WHERE a.request_id=r.id) AS actions "
                                   "FROM requests r ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def actions(self, request_id):
        with self.lock:
            rows = self.db.execute("SELECT * FROM actions WHERE request_id=? ORDER BY id", (request_id,)).fetchall()
        return [dict(r) for r in rows]

    def stats(self):
        with self.lock:
            row = self.db.execute("SELECT COUNT(*) AS total, SUM(outcome='SUCCESS') AS ok, "
                                  "SUM(outcome NOT IN ('SUCCESS','SKIPPED')) AS failed FROM actions").fetchone()
            reqs = self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
        return {"requests": reqs, "actions": row["total"], "successful_actions": row["ok"] or 0,
                "failed_actions": row["failed"] or 0}
