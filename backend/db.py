"""SQLite with JSON documents: a line is one document, a call is one row. Small and dependency-free."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from shared.settings import get_settings

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS lines (id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS calls (
  id TEXT PRIMARY KEY, line_id TEXT NOT NULL, kind TEXT NOT NULL, lang TEXT NOT NULL, status TEXT NOT NULL,
  created TEXT NOT NULL, ended TEXT, demo INTEGER NOT NULL DEFAULT 0, seeded INTEGER NOT NULL DEFAULT 0,
  offer_id TEXT, offer_response TEXT NOT NULL DEFAULT 'not_offered', kept INTEGER,
  record TEXT NOT NULL DEFAULT '{}', turns TEXT NOT NULL DEFAULT '[]', events TEXT NOT NULL DEFAULT '[]');
CREATE INDEX IF NOT EXISTS calls_line ON calls(line_id);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
-- The call log keeps every real or test call across resets (the reset wipes calls for the demo).
CREATE TABLE IF NOT EXISTS call_archive (id TEXT PRIMARY KEY, created TEXT NOT NULL, data TEXT NOT NULL);
"""

JSON_COLS = ("record", "turns", "events")


def conn() -> sqlite3.Connection:
    global _conn
    with _lock:
        if _conn is None:
            path = Path(get_settings().database_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            _conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
            _conn.row_factory = sqlite3.Row
            _conn.execute("PRAGMA journal_mode=WAL")
            _conn.executescript(SCHEMA)
        return _conn


def use(path: str) -> None:
    """Point at another database file (tests)."""
    global _conn
    with _lock:
        if _conn is not None:
            _conn.close()
        get_settings().database_path = path
        _conn = None


def _all(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    """Every read goes through the lock too: one connection is shared by the API's worker threads, and two
    unlocked reads at once fail with "bad parameter or other API misuse" (seen on the first live call)."""
    with _lock:
        return conn().execute(sql, args).fetchall()


def _one(sql: str, args: tuple = ()) -> sqlite3.Row | None:
    rows = _all(sql, args)
    return rows[0] if rows else None


def wipe() -> None:
    with _lock:
        archive_calls()
        conn().executescript("DELETE FROM lines; DELETE FROM calls; DELETE FROM kv;")


def archive_calls() -> None:
    """Copy every call that was really made (not the seeded history) into the archive, with its line's name."""
    lines = {r["id"]: json.loads(r["data"]) for r in _all("SELECT id, data FROM lines")}
    for r in _all("SELECT * FROM calls WHERE seeded = 0"):
        c = _call(r)
        line = lines.get(c["line_id"]) or {}
        c["line_name"], c["line_region"] = line.get("name"), line.get("region")
        conn().execute("INSERT OR REPLACE INTO call_archive (id, created, data) VALUES (?, ?, ?)",
                       (c["id"], c["created"], json.dumps(c)))


def archived_calls() -> list[dict]:
    return [json.loads(r["data"]) for r in _all("SELECT data FROM call_archive ORDER BY created")]


# ----------------------------------------------------------------------------------------------- lines
def put_line(line: dict) -> None:
    with _lock:
        conn().execute("INSERT OR REPLACE INTO lines (id, data) VALUES (?, ?)", (line["id"], json.dumps(line)))


def get_line(line_id: str) -> dict | None:
    row = _one("SELECT data FROM lines WHERE id = ?", (line_id,))
    return json.loads(row["data"]) if row else None


def all_lines() -> list[dict]:
    return [json.loads(r["data"]) for r in _all("SELECT data FROM lines ORDER BY id")]


# ----------------------------------------------------------------------------------------------- calls
def _call(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    out = dict(row)
    for k in JSON_COLS:
        out[k] = json.loads(out[k])
    return out


def put_call(call: dict) -> None:
    cols = ["id", "line_id", "kind", "lang", "status", "created", "ended", "demo", "seeded", "offer_id",
            "offer_response", "kept", "record", "turns", "events"]
    vals = [json.dumps(call.get(c, {} if c == "record" else [])) if c in JSON_COLS else call.get(c) for c in cols]
    vals[cols.index("demo")] = int(bool(call.get("demo")))
    vals[cols.index("seeded")] = int(bool(call.get("seeded")))
    vals[cols.index("offer_response")] = call.get("offer_response") or "not_offered"
    with _lock:
        conn().execute(f"INSERT OR REPLACE INTO calls ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", vals)


def get_call(call_id: str) -> dict | None:
    return _call(_one("SELECT * FROM calls WHERE id = ?", (call_id,)))


def calls_for(line_id: str) -> list[dict]:
    return [_call(r) for r in _all("SELECT * FROM calls WHERE line_id = ? ORDER BY created DESC", (line_id,))]


def all_calls() -> list[dict]:
    return [_call(r) for r in _all("SELECT * FROM calls ORDER BY created")]


def update_call(call_id: str, **fields) -> None:
    sets, vals = [], []
    for k, v in fields.items():
        sets.append(f"{k} = ?")
        vals.append(json.dumps(v) if k in JSON_COLS else v)
    with _lock:
        conn().execute(f"UPDATE calls SET {', '.join(sets)} WHERE id = ?", (*vals, call_id))


def append_log(call_id: str, turns: list[dict], events: list[dict]) -> None:
    with _lock:
        call = get_call(call_id)
        if call is None:
            return
        update_call(call_id, turns=call["turns"] + turns, events=call["events"] + events)


# ----------------------------------------------------------------------------------------------- kv
def kv_set(k: str, v) -> None:
    with _lock:
        conn().execute("INSERT OR REPLACE INTO kv (k, v) VALUES (?, ?)", (k, json.dumps(v)))


def kv_get(k: str, default=None):
    row = _one("SELECT v FROM kv WHERE k = ?", (k,))
    return json.loads(row["v"]) if row else default
