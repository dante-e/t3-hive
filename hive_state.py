"""Project-local settings and content-free delivery receipts."""
from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import time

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
    if path.resolve() != path.absolute():
        raise ValueError(f"Refusing redirected path {name}")
    return path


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
        if entry.exists() and (not entry.is_file() or entry.stat().st_nlink != 1):
            raise ValueError("Unsafe Hive state path")
    return path


@contextmanager
def transaction(root):
    path = state_path(root)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=0.25)) as db, db:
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
        if all_rows:
            return db.execute("DELETE FROM receipts").rowcount
        return db.execute("DELETE FROM receipts WHERE created < ?", (time.time() - RETENTION,)).rowcount
