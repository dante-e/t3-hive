"""Ideas: the general reason behind a finding, which may also hold in a teammate's part of the work.

A finding such as "kubectl prints /home/alice/.kube/config" only helps whoever works on kubectl. The idea
behind it, "errors print a path with the username", can be tested anywhere. Hive gives every idea to every
teammate once, collects where it held and where it failed, and keeps track of who really had it first.
"""
import re

from hive_rank import clean, features
from hive_state import CONFIG, digest, local, read_json

MAX_IDEA = 160
SAME = 0.6          # Share of common words from which two ideas count as one.
HEAD = 'Ideas from teammates that may hold in your part too. Tested one? hive_share the result with idea="#1", also when it fails:'


def enabled(root):
    return read_json(local(root, ".hive/" + CONFIG), {}).get("ideas", True)


def prepare(db):
    db.execute("""CREATE TABLE IF NOT EXISTS ideas(swarm TEXT, number INTEGER, source TEXT, text TEXT, created REAL,
        PRIMARY KEY(swarm, number))""")
    # told: when the idea reached this agent, or NULL. early: it already had a finding on the same thing by then.
    db.execute("""CREATE TABLE IF NOT EXISTS trials(swarm TEXT, number INTEGER, source TEXT, message TEXT,
        about TEXT, status TEXT, told REAL, early INTEGER, created REAL, PRIMARY KEY(swarm, number, message))""")


def receipt(place, number):
    return digest("idea", place.key, number)


def stems(text):
    # Good enough to see that "print paths" and "prints a path" are the same words.
    return {re.sub(r"(?:ing|ed|es|s)$", "", w)[:7] for w in features(text).words}


def find(db, place, text):
    """The number of an idea, named by its number or in nearly the same words."""
    named = re.match(r"\s*(?:idea\s*)?#?(\d{1,4})\b", text, re.I)
    if named and (text.lstrip()[:1] == "#" or text.strip().isdigit() or text.casefold().lstrip().startswith("idea")):
        row = db.execute("SELECT number FROM ideas WHERE swarm=? AND number=?", (place.key, int(named[1]))).fetchone()
        return row[0] if row else 0
    words = stems(text)
    scored = [(len(words & old) / max(1, len(words | old)), number) for number, old in (
        (n, stems(t)) for n, t in db.execute("SELECT number,text FROM ideas WHERE swarm=?", (place.key,)))]
    score, number = max(scored, default=(0, None))
    return number if score >= SAME else None


def record(db, place, text, finding, everything, now):
    """Attach a finding to an idea, new or known. Returns one sentence for the agent."""
    text = clean(text)[:MAX_IDEA]
    number = find(db, place, text)
    if number == 0:
        return "There is no idea with that number, so Hive saved only the finding."
    new = number is None
    if new:
        number = db.execute("SELECT coalesce(max(number),0)+1 FROM ideas WHERE swarm=?", (place.key,)).fetchone()[0]
        db.execute("INSERT INTO ideas VALUES(?,?,?,?,?)", (place.key, number, place.me, text, now))
    told = db.execute("SELECT created FROM receipts WHERE swarm=? AND target=? AND message=?",
                      (place.key, place.me, receipt(place, number))).fetchone()
    names = features(finding.text).entities
    early = told is not None and any(
        s.source == place.me and s.message != finding.message and int(s.updated) <= told[0]
        and names & features(s.text).entities for s in everything)
    db.execute("INSERT OR REPLACE INTO trials VALUES(?,?,?,?,?,?,?,?,?)",
               (place.key, number, place.me, finding.message, finding.about, finding.status,
                told[0] if told else None, int(early), now))
    if new:
        return f"Teammates get your idea as #{number}."
    if early:
        return f"Added to idea #{number}. You had already shared this when that idea reached you, so it counts as your own find."
    return f"Added to idea #{number}."


def results(db, place, number):
    """Each agent's best result for one idea, in order of time."""
    best = {}
    for source, about, status, told, early in db.execute(
            "SELECT source,about,status,told,early FROM trials WHERE swarm=? AND number=? ORDER BY created",
            (place.key, number)):
        old = best.get(source)
        if old is None or (old[1] == "dead-end" and status != "dead-end"):
            best[source] = about, status, told is not None and not early
    return best


def quoted(text):
    from hive_share import quote
    return quote(text)


def fresh(db, place, everything, now, room, limit):
    """Ideas that this agent has neither received nor tested. The ones that held most often come first."""
    from hive_delivery import tokens
    seen = {m for m, in db.execute("SELECT message FROM receipts WHERE swarm=? AND target=?", (place.key, place.me))}
    rows = []
    for number, source, text in db.execute(
            "SELECT number,source,text FROM ideas WHERE swarm=? ORDER BY created DESC", (place.key,)).fetchall():
        found = results(db, place, number)
        held = {s: r for s, r in found.items() if r[1] != "dead-end"}
        if source == place.me or place.me in found or receipt(place, number) in seen or not held:
            continue
        rows.append((len(held), number, text, held))
    rows.sort(key=lambda r: -r[0])
    lines = []
    for _, number, text, held in rows:
        where = "; ".join(r[0] for r in list(held.values())[:3] if r[0])
        who = ", ".join(place.names.get(s, "teammate") for s in list(held)[:3])
        line = f"- #{number} from {who}: {quoted(text + (f' (seen in: {where})' if where else ''))}"
        cost = tokens(line)
        if cost > room:
            continue
        db.execute("INSERT OR IGNORE INTO receipts VALUES(?,?,?,?,?,?,?)",
                   (place.key, place.me, receipt(place, number), "", cost, "tool", int(now)))
        lines.append(line)
        room -= cost
        if len(lines) == limit:
            break
    return lines


def board(db, place, now, limit=12):
    """Where each idea held, where it failed and who has not tested it."""
    lines = []
    for number, text in db.execute(
            "SELECT number,text FROM ideas WHERE swarm=? ORDER BY number LIMIT ?", (place.key, limit)).fetchall():
        found = results(db, place, number)
        parts = []
        for i, (source, (_, status, after)) in enumerate(found.items()):
            how = "first" if not i else "after the idea" if after else "on its own"
            what = {"dead-end": "fails", "hunch": "maybe"}.get(status, "holds")
            parts.append(f"{what} for {place.names.get(source, 'teammate')} ({how})")
        rest = [n for k, n in place.names.items() if k not in found and k != place.lead and k not in place.gone]
        if rest:
            parts.append("not tested by " + ", ".join(rest[:6]))
        lines.append(f"- #{number} {quoted(text)}: " + "; ".join(parts))
    return lines
