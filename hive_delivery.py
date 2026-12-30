"""Read-only T3 identity checks shared by automatic Hive transports."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import sqlite3

from hive import DB, PREFIX

ROOT = Path(__file__).resolve().parent
ACTIVE = ("preparing", "starting", "running", "waiting")


@contextmanager
def snapshot(path):
    # mode=ro still sees committed WAL records. Never create a missing T3 DB.
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=0.15)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        yield db


@dataclass(frozen=True)
class Recipient:
    project: str
    thread: str
    run: str


def recipient(db, root, current=None, session_id=None):
    """Require one live T3 run in this checkout. Only Codex hooks pass a session."""
    if session_id is not None:
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("Missing hook session")
        rows = db.execute(f"""
            SELECT p.thread_id FROM {PREFIX}provider_threads p
            JOIN {PREFIX}threads t ON t.thread_id=p.thread_id
              AND t.active_provider_thread_id=p.provider_thread_id
            WHERE p.driver='codex' AND p.status='active'
              AND t.deleted_at IS NULL AND t.archived_at IS NULL
              AND CASE WHEN json_valid(p.payload_json)
                  THEN json_extract(p.payload_json,'$.nativeThreadRef.nativeId') END=?
            LIMIT 2""", (session_id,)).fetchall()
        if len(rows) != 1 or (current and current != rows[0][0]):
            raise ValueError("Missing, ambiguous or conflicting Codex session binding")
        current = rows[0][0]
    if not current:
        raise ValueError("Missing T3CODE_THREAD_ID")
    rows = db.execute(f"""
        SELECT t.project_id, p.workspace_root, r.run_id
        FROM {PREFIX}threads t JOIN projection_projects p USING(project_id)
        JOIN {PREFIX}runs r ON r.thread_id=t.thread_id
        WHERE t.thread_id=? AND t.deleted_at IS NULL AND t.archived_at IS NULL
          AND p.deleted_at IS NULL AND p.archived_at IS NULL
          AND r.status IN (?,?,?,?) AND r.completed_at IS NULL LIMIT 2""",
                      (current, *ACTIVE)).fetchall()
    if len(rows) != 1:
        raise ValueError("No unique active T3 run")
    project, workspace, run = rows[0]
    if not workspace or not Path(workspace).is_absolute() or Path(workspace).resolve() != Path(root).resolve():
        raise ValueError("T3 project root does not match this Hive installation")
    return Recipient(project, current, run)
