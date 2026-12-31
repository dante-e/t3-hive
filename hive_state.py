"""Project-local settings, content-free delivery receipts and findings that agents chose to share."""
from contextlib import closing, contextmanager
from contextvars import ContextVar
import hashlib
import json
from pathlib import Path
import sqlite3
import stat
import tempfile
import time

# Set per call. It lives here because hive.py can be loaded both as a script and as a module.
SESSION = ContextVar("hive_session", default="")
SOURCE = Path(__file__).resolve().parent
PROJECT = SOURCE


def script_args(root, filename):
    """Keep code in the Hive checkout and configuration in the selected project."""
    if root == SOURCE:
        return [str(SOURCE / filename)]
    prefix = [str(SOURCE / "hive_in.py"), str(root)]
    return prefix + (["adapters"] if filename == "t3_delivery.py" else [])


CONFIG = "automatic.json"
RECEIPTS = ".hive/receipts.sqlite3"
RETENTION = 7 * 24 * 3600


def local(root, name):
    """Keep generated files in this checkout, including on junction-aware Windows."""
    path = root / name
    for wait in (0.01, 0.03, 0.1, None):
        if path.resolve() == path.absolute():
            return path
        # Windows can misreport a file that another agent is creating or deleting right now.
        # A real link still points elsewhere on the next look.
        if wait:
            time.sleep(wait)
    raise ValueError(f"Refusing redirected path {name}")


def read_json(path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.name == ".hive":
        # Receipts and local paths should never show up in the selected project's Git status.
        ignore = path.parent / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
    f = tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False)
    tmp = Path(f.name)
    try:
        with f:
            json.dump(value, f, indent=2)
            f.write("\n")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def digest(*values):
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def state_path(root):
    path = local(root, RECEIPTS)
    # Refuse to open another database through a link, including a linked journal.
    for suffix in ("", "-journal", "-wal", "-shm"):
        entry = local(root, RECEIPTS + suffix)
        try:
            info = entry.lstat()  # One look: another agent's journal can vanish at any moment.
        except OSError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
            raise ValueError("Unsafe Hive state path")
    return path


@contextmanager
def transaction(root, timeout=0.25):
    path = state_path(root)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=timeout)) as db, db:
        # Keep the check, token reservation and insert atomic across separate hook processes.
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS receipts(
            swarm TEXT, target TEXT, message TEXT, fingerprint TEXT,
            cost INTEGER, event TEXT, created INTEGER,
            PRIMARY KEY(swarm, target, message))""")
        db.execute("CREATE INDEX IF NOT EXISTS receipts_time ON receipts(created)")
        yield db


def purge(root, *, all_rows=False):
    if not state_path(root).exists():
        return 0
    with transaction(root) as db:
        for table in ("shares", "asks", "ideas", "trials", "claims", "waits", "tries", "members"):
            if db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone():
                db.execute(f"DELETE FROM {table} WHERE created < ?",
                           (float("inf") if all_rows else time.time() - RETENTION,))
        if all_rows:
            return db.execute("DELETE FROM receipts").rowcount
        return db.execute("DELETE FROM receipts WHERE created < ?", (time.time() - RETENTION,)).rowcount
