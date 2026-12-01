from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.core.ids import opaque_id


def now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class Database:
    def __init__(self, path: Path | None = None):
        self.path = path or settings.database_path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                  session_id TEXT PRIMARY KEY, cap_hash TEXT UNIQUE NOT NULL,
                  live_authorized INTEGER NOT NULL DEFAULT 0, expires_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                  run_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
                  idempotency_key TEXT NOT NULL, request_hash TEXT NOT NULL,
                  snapshot_json TEXT NOT NULL, cancel_requested INTEGER NOT NULL DEFAULT 0,
                  bundle_path TEXT, bundle_etag TEXT,
                  UNIQUE(session_id, idempotency_key),
                  FOREIGN KEY(session_id) REFERENCES sessions(session_id)
                );
                CREATE TABLE IF NOT EXISTS events (
                  run_id TEXT NOT NULL, seq INTEGER NOT NULL, event_json TEXT NOT NULL,
                  PRIMARY KEY(run_id, seq), FOREIGN KEY(run_id) REFERENCES runs(run_id)
                );
                CREATE TABLE IF NOT EXISTS artifacts (
                  artifact_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, logical_name TEXT NOT NULL,
                  version INTEGER NOT NULL, meta_json TEXT NOT NULL, storage_path TEXT NOT NULL,
                  UNIQUE(run_id, logical_name, version), FOREIGN KEY(run_id) REFERENCES runs(run_id)
                );
                CREATE TABLE IF NOT EXISTS references_tbl (
                  reference_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, run_id TEXT,
                  meta_json TEXT NOT NULL, storage_path TEXT NOT NULL,
                  FOREIGN KEY(session_id) REFERENCES sessions(session_id)
                );
                """
            )

    def create_session(self, cap_hash: str) -> dict[str, Any]:
        session_id = opaque_id("session")
        expires = (datetime.now(UTC) + timedelta(hours=12)).isoformat().replace("+00:00", "Z")
        with self.connect() as conn:
            conn.execute("INSERT INTO sessions VALUES (?,?,0,?)", (session_id, cap_hash, expires))
        return {"session_id": session_id, "live_authorized": False, "expires_at": expires}

    def session_for_hash(self, cap_hash: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE cap_hash=? AND expires_at>?", (cap_hash, now_iso())).fetchone()
        return dict(row) if row else None

    def authorize_session(self, session_id: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE sessions SET live_authorized=1 WHERE session_id=?", (session_id,))

    def find_idempotent(self, session_id: str, key: str) -> tuple[str, str] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT run_id,request_hash FROM runs WHERE session_id=? AND idempotency_key=?", (session_id, key)).fetchone()
        return (row["run_id"], row["request_hash"]) if row else None

    def create_run(self, snapshot: dict[str, Any], session_id: str, key: str, request_hash: str) -> None:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT INTO runs(run_id,session_id,idempotency_key,request_hash,snapshot_json) VALUES (?,?,?,?,?)",
                (snapshot["run_id"], session_id, key, request_hash, json.dumps(snapshot, separators=(",", ":"))))
            conn.execute("COMMIT")

    def get_run(self, run_id: str, session_id: str | None = None) -> dict[str, Any] | None:
        query = "SELECT snapshot_json FROM runs WHERE run_id=?"
        params: tuple[Any, ...] = (run_id,)
        if session_id:
            query += " AND session_id=?"; params += (session_id,)
        with self.connect() as conn:
            row = conn.execute(query, params).fetchone()
        return json.loads(row["snapshot_json"]) if row else None

    def save_run(self, snapshot: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE runs SET snapshot_json=? WHERE run_id=?", (json.dumps(snapshot,separators=(",",":")), snapshot["run_id"]))

    def append_event(self, snapshot: dict[str, Any], event_type: str, source_kind: str, source_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            seq = conn.execute("SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE run_id=?", (snapshot["run_id"],)).fetchone()[0]
            event = {"schemaVersion":1,"run_id":snapshot["run_id"],"seq":seq,"occurred_at":now_iso(),"event_type":event_type,
                "source_kind":source_kind,"source_id":source_id,"payload":payload}
            snapshot["last_event_seq"] = seq
            snapshot["revision"] += 1
            snapshot["updated_at"] = event["occurred_at"]
            conn.execute("INSERT INTO events VALUES (?,?,?)", (snapshot["run_id"],seq,json.dumps(event,separators=(",",":"))))
            conn.execute("UPDATE runs SET snapshot_json=? WHERE run_id=?", (json.dumps(snapshot,separators=(",",":")),snapshot["run_id"]))
            conn.execute("COMMIT")
        return event

    def events_after(self, run_id: str, after: int) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows=conn.execute("SELECT event_json FROM events WHERE run_id=? AND seq>? ORDER BY seq",(run_id,after)).fetchall()
        return [json.loads(row["event_json"]) for row in rows]

    def request_cancel(self, run_id: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE runs SET cancel_requested=1 WHERE run_id=?",(run_id,))

    def cancelled(self, run_id: str) -> bool:
        with self.connect() as conn:
            row=conn.execute("SELECT cancel_requested FROM runs WHERE run_id=?",(run_id,)).fetchone()
        return bool(row and row[0])

    def add_artifact(self, meta: dict[str, Any], path: Path) -> None:
        with self.connect() as conn:
            conn.execute("INSERT INTO artifacts VALUES (?,?,?,?,?,?)",(meta["artifact_id"],meta["run_id"],meta["logical_name"],meta["version"],json.dumps(meta,separators=(",",":")),str(path)))

    def artifact(self, artifact_id: str) -> tuple[dict[str, Any], Path] | None:
        with self.connect() as conn:
            row=conn.execute("SELECT meta_json,storage_path FROM artifacts WHERE artifact_id=?",(artifact_id,)).fetchone()
        return (json.loads(row["meta_json"]),Path(row["storage_path"])) if row else None

    def artifacts_for_run(self, run_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows=conn.execute("SELECT meta_json FROM artifacts WHERE run_id=? ORDER BY rowid",(run_id,)).fetchall()
        return [json.loads(row["meta_json"]) for row in rows]

    def add_reference(self, session_id: str, meta: dict[str, Any], path: Path) -> None:
        with self.connect() as conn:
            conn.execute("INSERT INTO references_tbl VALUES (?,?,?,?,?)",(meta["reference_id"],session_id,None,json.dumps(meta,separators=(",",":")),str(path)))

    def references_for_session(self, session_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows=conn.execute("SELECT meta_json FROM references_tbl WHERE session_id=? ORDER BY rowid",(session_id,)).fetchall()
        return [json.loads(row["meta_json"]) for row in rows]

    def reference(self, reference_id: str, session_id: str | None = None) -> tuple[dict[str, Any],Path] | None:
        q="SELECT meta_json,storage_path FROM references_tbl WHERE reference_id=?"; params=[reference_id]
        if session_id: q+=" AND session_id=?"; params.append(session_id)
        with self.connect() as conn: row=conn.execute(q,params).fetchone()
        return (json.loads(row["meta_json"]),Path(row["storage_path"])) if row else None

    def claim_references(self, run_id: str, session_id: str, ids: list[str]) -> list[dict[str, Any]]:
        refs=[]
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for ref_id in ids:
                row=conn.execute("SELECT meta_json FROM references_tbl WHERE reference_id=? AND session_id=? AND run_id IS NULL",(ref_id,session_id)).fetchone()
                if not row: conn.execute("ROLLBACK"); raise ValueError(f"reference unavailable: {ref_id}")
                refs.append(json.loads(row[0]))
            for ref_id in ids: conn.execute("UPDATE references_tbl SET run_id=? WHERE reference_id=?",(run_id,ref_id))
            conn.execute("COMMIT")
        return refs

    def set_bundle(self, run_id: str, path: Path, etag: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE runs SET bundle_path=?,bundle_etag=? WHERE run_id=?",(str(path),etag,run_id))

    def bundle(self, run_id: str) -> tuple[Path,str] | None:
        with self.connect() as conn: row=conn.execute("SELECT bundle_path,bundle_etag FROM runs WHERE run_id=?",(run_id,)).fetchone()
        return (Path(row[0]),row[1]) if row and row[0] else None


db = Database()
