"""One team on several computers: one computer hosts Hive, and agents everywhere send their calls to it.

    python hive.py host                       on the computer that keeps the findings
    python hive.py join http://HOST:8790      on every computer with agents, also the first one

Only what agents tell Hive travels: findings, questions, claims and their names. T3's database stays where it is.
Every request needs the key that "host" makes. The connection itself is not encrypted, so use it inside a private
network such as Tailscale, or behind an SSH tunnel.
"""
from contextlib import closing
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
import urllib.error
import urllib.request

from hive_state import RETENTION, digest, local, read_json, state_path, transaction, write_json

HOST, REMOTE = ".hive/host.json", ".hive/remote.json"
PORT = 8790
MAX_BODY = 32_000
MAX_NAME = 40
MAX_MEMBERS = 128
TIMEOUT = 8
QUICK = 3           # ... when an agent starts
LOOK = 10           # Seconds between looks at whether this agent is still working
SILENT = 900        # A teammate that did not say goodbye counts as gone after this many seconds without a call.
ACTIONS = {"share": ("about", "finding", "status", "next", "idea", "code"), "look": ("query", "next", "limit"), "reserve": ("names", "drop")}


class Refused(ValueError):
    pass


# The computer that hosts

def named(text, what):
    from hive_rank import DANGEROUS, SENSITIVE, clean
    text = clean(str(text or ""))[:MAX_NAME].replace('"', "'")
    if not text or DANGEROUS.search(text) or SENSITIVE.search(text):
        raise ValueError(f"The {what} is missing or can't be used.")
    return text


def enter(root, team, me, name, gone=()):
    """Note that this agent is here, and return where it stands."""
    from hive_share import Place
    import hive_claims
    import hive_ideas
    team, name, now = named(team, "team name").casefold(), named(name, "agent name"), time.time()
    if not re.fullmatch(r"[0-9a-f]{64}", str(me)):
        raise ValueError("The agent's ID is missing.")
    key = digest("team", team)
    with transaction(root, timeout=3) as db:
        db.execute("CREATE TABLE IF NOT EXISTS members(swarm TEXT, source TEXT, name TEXT, created REAL, seen REAL, gone INTEGER, PRIMARY KEY(swarm, source))")
        db.execute("DELETE FROM members WHERE seen<?", (now - RETENTION,))
        known = db.execute("SELECT 1 FROM members WHERE swarm=? AND source=?", (key, me)).fetchone()
        if not known and db.execute("SELECT count(*) FROM members WHERE swarm=?", (key,)).fetchone()[0] >= MAX_MEMBERS:
            raise ValueError("This team is full.")
        db.execute("""INSERT INTO members VALUES(?,?,?,?,?,0) ON CONFLICT(swarm, source)
            DO UPDATE SET name=excluded.name, seen=excluded.seen, gone=0""", (key, me, name, now, now))
        for other in list(gone)[:MAX_MEMBERS]:
            db.execute("UPDATE members SET gone=1 WHERE swarm=? AND source=? AND source<>?", (key, str(other), me))
        rows = db.execute("SELECT source,name,created,seen,gone FROM members WHERE swarm=? ORDER BY created", (key,)).fetchall()
    names = {}
    # Two agents with one name stay apart. One that is still here keeps its plain name.
    for source, called, *_ in sorted(rows, key=lambda row: (row[4] and row[0] != me, row[2])):
        names[source] = called if called not in names.values() else f"{called} {source[:4]}"
    away = tuple(source for source, _, _, seen, left in rows if source != me and (left or seen < now - SILENT))
    since = next(created for source, _, created, *_ in rows if source == me)
    return Place(key, me, names, "", [], [], (), (), int(since), "", hive_ideas.enabled(root), team, hive_claims.enabled(root), away)


def answer(root, request):
    from hive_share import look, reserve, share
    if not isinstance(request, dict):
        raise ValueError("Send a JSON object.")
    action, given = request.get("action"), request.get("args") or {}
    place = enter(root, request.get("team"), request.get("id"), request.get("name"), request.get("gone") or ())
    if action == "leave":
        with transaction(root, timeout=3) as db:
            db.execute("UPDATE members SET gone=1 WHERE swarm=? AND source=?", (place.key, place.me))
        return "Left."
    if action == "hello":
        return json.dumps({"claims": place.claims, "ideas": place.with_ideas, "teammates": len(place.names) - 1 - len(place.gone)})
    if action not in ACTIONS or not isinstance(given, dict) or set(given) - set(ACTIONS[action]):
        raise ValueError("Unknown Hive action.")
    if any(not isinstance(v, int if k == "limit" else str) for k, v in given.items()):
        raise ValueError("Wrong kind of value.")
    return {"share": share, "look": look, "reserve": reserve}[action](**given, root=root, place=place)


def server(root, bind="127.0.0.1", port=PORT, key=None):
    root = Path(root).resolve()
    key = key or host_key(root)

    class Handler(BaseHTTPRequestHandler):
        timeout = 15
        server_version, sys_version = "Hive", ""

        def do_GET(self):
            self.reply(200, {"text": "Hive"})

        def do_POST(self):
            given = self.headers.get("Authorization", "")
            if not hmac.compare_digest(given.encode(), f"Bearer {key}".encode()):
                return self.reply(401, {"error": "Wrong key for this Hive host."})
            try:
                size = int(self.headers.get("Content-Length", ""))
            except ValueError:
                size = -1
            if not 0 < size <= MAX_BODY:
                return self.reply(413, {"error": "That is too long for Hive."})
            try:
                self.reply(200, {"text": answer(root, json.loads(self.rfile.read(size)))})
            except (ValueError, TypeError) as problem:
                self.reply(400, {"error": str(problem)[:300]})
            except (sqlite3.Error, OSError):
                self.reply(503, {"error": "Hive's host is busy. Try again, or continue without it."})

        def reply(self, status, value):
            body = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True

        def log_message(self, *args):
            pass

    class Server(ThreadingHTTPServer):
        daemon_threads = True

    return Server((bind, port), Handler)


def host_key(root):
    path = local(root, HOST)
    saved = read_json(path, {})
    if not saved.get("key"):
        saved = {"key": secrets.token_urlsafe(32)}
        write_json(path, saved)
        os.chmod(path, 0o600)
    return saved["key"]


# Every computer with agents

def settings(root):
    """Which host this project uses, or None when Hive stays on this computer."""
    if os.environ.get("HIVE_DISABLED") == "1":
        return None
    saved = read_json(local(Path(root).resolve(), REMOTE), {})
    url, key = os.environ.get("HIVE_HOST") or saved.get("url"), os.environ.get("HIVE_KEY") or saved.get("key")
    return (url.rstrip("/"), key) if url and key else None


def join(root, url, key):
    if not re.fullmatch(r"https?://[^\s/]+(?::\d+)?/?", url or ""):
        raise ValueError("Give the host's address, such as http://100.64.0.1:8790")
    path = local(Path(root).resolve(), REMOTE)
    write_json(path, {"url": url.rstrip("/"), "key": key})
    os.chmod(path, 0o600)


def leave(root):
    local(Path(root).resolve(), REMOTE).unlink(missing_ok=True)


def identity(root, current=None, path=None):
    """Team, ID and name of the calling agent, and which of its teammates here have stopped.

    In T3 they come from the thread's title, such as "[blue] Fix login". Elsewhere HIVE_TEAM and HIVE_NAME say it.
    Without a team the agent keeps to the Hive on this computer.
    """
    if os.environ.get("HIVE_TEAM"):
        name = os.environ.get("HIVE_NAME") or "agent " + digest(os.environ["HIVE_TEAM"], os.getppid())[:6]
        return os.environ["HIVE_TEAM"], digest("name", os.environ["HIVE_TEAM"], name), name, []
    from hive import DB, PREFIX, caller
    from hive_delivery import ACTIVE, SQUAD, Jobs, recipient, snapshot, squad_of
    try:
        with snapshot(path or DB) as db:
            target = recipient(db, Path(root).resolve(), current or caller(path))
            team = squad_of(db, target.thread)
            if not team:
                return None

            def about(thread, run):
                job = Jobs(db).find(thread, run)
                return digest("thread", thread, job[0]["run_id"]) if job else ""
            title, = db.execute(f"SELECT json_extract(payload_json,'$.title') FROM {PREFIX}threads WHERE thread_id=?", (target.thread,)).fetchone()
            gone = []
            for thread, run, status, done in db.execute(f"""SELECT t.thread_id, r.run_id, r.status, r.completed_at FROM {PREFIX}threads t
                    JOIN {PREFIX}runs r ON r.thread_id=t.thread_id WHERE t.project_id=? AND t.thread_id<>?
                    AND r.ordinal=(SELECT max(ordinal) FROM {PREFIX}runs WHERE thread_id=t.thread_id)
                    AND json_extract(t.payload_json,'$.title') LIKE '[%' ORDER BY r.requested_at DESC LIMIT 64""", (target.project, target.thread)).fetchall():
                if (done or status not in ACTIVE) and squad_of(db, thread) == team:
                    gone.append(about(thread, run))
            return team, about(target.thread, target.run), SQUAD.sub("", title, count=1).strip() or "agent", [g for g in gone if g]
    except (sqlite3.Error, OSError):
        raise ValueError("Hive can't read who is calling. Continue without it.")


def call(root, action, args=None, who=None, where=None, timeout=TIMEOUT):
    """Send one call to the host. Every problem is a ValueError with one line for the agent."""
    url, key = where or settings(root)
    team, me, name, gone = who
    body = json.dumps({"team": team, "id": me, "name": name, "gone": gone, "action": action, "args": args or {}}).encode()
    request = urllib.request.Request(url, body, {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        # No proxy: the host is in a private network.
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout) as reply:
            return json.loads(reply.read())["text"]
    except urllib.error.HTTPError as problem:
        with closing(problem):
            try:
                raise Refused(json.loads(problem.read())["error"]) from None
            except (ValueError, KeyError) as unclear:
                if isinstance(unclear, Refused):
                    raise
                raise Refused("Hive's host answered something unexpected. Continue without it.") from None
    except (OSError, ValueError, KeyError):
        raise Refused("Hive's host does not answer. Continue without it, and try again later.") from None


def welcome(root):
    """What the host offers this agent, None when it uses the Hive on this computer, or {} when the host is away."""
    from hive_share import enabled
    try:
        who = identity(root) if settings(root) and enabled(root) else None
    except ValueError:
        return None
    if not who:
        return None
    try:
        return json.loads(call(root, "hello", who=who, timeout=QUICK))
    except ValueError:
        return {}


def attend(root, stop, look=identity, every=LOOK):
    """Tell the host when this agent finishes, and that it is still here while it thinks for a long time.

    The host only hears from agents that call it, and nobody on another computer can see that one has stopped.
    """
    who, away, spoke = None, 0, time.time()
    while not stop.wait(every):
        try:
            now = look(root)
            who, away = now or who, 0
        except ValueError:
            away += 1
        except Exception:  # This must never end the agent's Hive.
            continue
        try:
            if who and away == 2:  # Not on the first miss: T3 may just be writing.
                call(root, "leave", who=who, timeout=QUICK)
            elif who and not away and time.time() - spoke > SILENT / 3:
                spoke = time.time()
                call(root, "hello", who=who, timeout=QUICK)
        except (ValueError, TypeError):
            pass


def command(root, action, url="", bind="127.0.0.1", port=PORT):
    """The commands for people: host, join and leave."""
    import getpass
    import sys
    if action == "leave":
        leave(root)
        return print("This project uses the Hive on this computer again.")
    if action == "join":
        if not url:
            raise ValueError("Give the host's address, such as http://100.64.0.1:8790")
        # Not an argument, since other programs can read those.
        if not os.environ.get("HIVE_KEY") and os.environ.get("T3CODE_THREAD_ID") and (os.name == "nt" or sys.stdin.isatty()):
            raise ValueError("Nobody can type the key here. Put it in HIVE_KEY for this one command, without showing it.")
        key = os.environ.get("HIVE_KEY") or (getpass.getpass("Key: ") if sys.stdin.isatty() else sys.stdin.readline()).strip()
        if not key:
            raise ValueError("The host's key is missing.")
        reply = call(root, "hello", who=("setup check", digest("setup", str(root)), "setup", []), where=(url.rstrip("/"), key))
        call(root, "leave", who=("setup check", digest("setup", str(root)), "setup", []), where=(url.rstrip("/"), key))
        join(root, url, key)
        return print(f"Joined. The host answers: {reply}\nAgents whose title starts with a team name, such as [blue], now share through it.")
    with closing(server(root, bind, port)) as running:
        print(f"Hive's host listens on {bind}:{running.server_address[1]}. The key is in {local(Path(root).resolve(), HOST)}", flush=True)
        if bind == "127.0.0.1":
            print("Only this computer can reach it. Use --bind with your private network's address for others.", flush=True)
        try:
            running.serve_forever()
        except KeyboardInterrupt:
            pass


def routed(root, action, args, nearby):
    """Use the shared host when this agent is in a named team, otherwise the Hive on this computer."""
    from hive_share import enabled
    if settings(root) and enabled(root):
        who = identity(root)
        if who:
            return call(root, action, args, who)
    return nearby()
