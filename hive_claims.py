"""Claims: who works on what, so that no two agents do the same thing.

An agent names what it could do next, best first. The first names that are still free become its own, a few at
a time, and everyone else hears that they are taken. A claim is advice and not a lock: Hive cannot stop anyone.

Three rules keep a team from standing still:
- Only a claim says that somebody works on something. A plan or a guess does not.
- A claim does not hold others up. When teammates wait for it too long, one of them may try it as well.
- An agent that is about to stop asks what is left, and gets some of it.

Off by default. In races it removed most double work, but teams were not faster on average.
"""
import re
import time

from hive_rank import STOP, clean, features
from hive_state import CONFIG, local, read_json

MAX_HELD = 3        # Unfinished claims of one agent. A longer list only reserves the first free ones.
MAX_OPEN = 6        # Names that nobody has, suggested in one reply
MAX_LISTED = 10     # ... and of the agent's own list that are not free
MAX_NAMES = 40
MAX_ASKED = 4       # A question about more names than this is a look around, not somebody waiting.
WAITS = 300         # A question counts as waiting for this many seconds.
STUCK = 60, 120, 600  # Seconds until a teammate may help: at least, before the team's pace is known, at most
SILENT = 900        # A claim ends when its agent has not used Hive for this many seconds, or has stopped.


def enabled(root):
    return read_json(local(root, ".hive/" + CONFIG), {}).get("claims", False)


def prepare(db):
    # source: whose it is, or '' for something that an agent wanted but could not have yet. done: it moved on.
    # lost: whose it was before a teammate without work took it over, until that agent has heard so.
    db.execute("""CREATE TABLE IF NOT EXISTS claims(swarm TEXT, name TEXT, source TEXT, done INTEGER, seen REAL,
        created REAL, lost TEXT DEFAULT '', PRIMARY KEY(swarm, name))""")
    db.execute("""CREATE TABLE IF NOT EXISTS waits(swarm TEXT, name TEXT, source TEXT, created REAL,
        PRIMARY KEY(swarm, name, source))""")
    # Who else is on something. kind: 'help' beside its owner, 'pass' when an agent gave it up,
    # or 'want' when it asked for more than it could hold.
    db.execute("""CREATE TABLE IF NOT EXISTS tries(swarm TEXT, name TEXT, source TEXT, kind TEXT, created REAL,
        PRIMARY KEY(swarm, name, source))""")


RANGE = re.compile(r"\b([a-z][\w.-]*?)(\d+)\s*(?:\.{2,3}|-|\u2013|\bto\b|\bthrough\b)\s*\1(\d+)\b", re.I)


def spell_out(match):
    """r_01..r_04 is r_01, r_02, r_03, r_04."""
    word, first, last = match[1], int(match[2]), int(match[3])
    if not first < last < first + MAX_NAMES:
        return match[0]
    return ", ".join(f"{word}{i:0{len(match[2])}}" for i in range(first, last + 1))


def names_in(text, prose=False):
    """The exact names in a list. With prose, a part such as "the login form" is a name too."""
    found = []
    for part in re.split(r"[,;\n]|\band\b", RANGE.sub(spell_out, text)):
        part = clean(part).strip(" .:").casefold()
        words = [w.strip(".") for w in re.findall(r"[\w./\\-]+", part)]
        words = [w for w in words if w and w not in STOP]
        if words and all(features(w).entities or re.search(r"\d", w) for w in words):
            found += words
        elif words and prose:
            found.append(part[:80])
    return list(dict.fromkeys(found))[:MAX_NAMES]


def proven(shared):
    """Who shared something proven about each name, and when."""
    found = {}
    for s in shared:
        if s.status == "proven":
            for name in names_in(s.about, True):
                own = found.setdefault(name, {})
                own[s.source] = max(s.updated, own.get(s.source, 0))
    return found


def finished_by(known, name, source, created):
    """Whether an agent proved this since it took it. Taking something again opens it again."""
    return known.get(name, {}).get(source, 0) >= created


def tries(db, place, kind):
    """Who helps with what since when, or who gave it up."""
    found = {}
    for name, source, created in db.execute("SELECT name,source,created FROM tries WHERE swarm=? AND kind=? ORDER BY created", (place.key, kind)):
        found.setdefault(name, {})[source] = created
    return found


def note(db, place, name, kind, now):
    db.execute("INSERT OR REPLACE INTO tries VALUES(?,?,?,?,?)", (place.key, name, place.me, kind, now))


def give_back(db, place, name):
    """Its owner is no longer on it. A helper goes on as the owner."""
    helper = next(iter(tries(db, place, "help").get(name, {}).items()), None)
    if helper:
        db.execute("DELETE FROM tries WHERE swarm=? AND name=? AND source=?", (place.key, name, helper[0]))
    source, created = helper or ("", None)
    db.execute("UPDATE claims SET source=?, created=coalesce(?,created), seen=max(seen,coalesce(?,0)) WHERE swarm=? AND name=?",
               (source, created, created, place.key, name))


def patience(rows, known):
    """How long an owner may take before a teammate helps: twice what this team usually needs."""
    took = sorted(known[name][source] - created for name, (source, _, created) in rows.items()
                  if finished_by(known, name, source, created))
    least, unknown, most = STUCK
    return min(most, max(least, 2 * took[len(took) // 2])) if len(took) > 2 else unknown


def free(db, place, shared, now):
    """Give back what an agent left behind when it stopped. What it had proven by then is finished."""
    known = proven(shared)
    for source in place.gone:
        db.execute("DELETE FROM tries WHERE swarm=? AND source=? AND kind='help'", (place.key, source))
    for source in place.gone:
        for name, created in db.execute("SELECT name,created FROM claims WHERE swarm=? AND source=? AND done=0", (place.key, source)).fetchall():
            if finished_by(known, name, source, created):
                db.execute("UPDATE claims SET done=1 WHERE swarm=? AND name=?", (place.key, name))
    db.execute("UPDATE claims SET seen=? WHERE swarm=? AND source=?", (now, place.key, place.me))
    for name, source, seen in db.execute("SELECT name,source,seen FROM claims WHERE swarm=? AND source<>'' AND done=0", (place.key,)).fetchall():
        if source in place.gone or seen < now - SILENT:
            give_back(db, place, name)


def settle(db, place, about, status, plan, now):
    """An agent that shares something and goes on to something else is finished with it. It hears so, since it may not be."""
    upcoming, done = names_in(plan), []
    helps = tries(db, place, "help")
    for name in names_in(about, True):
        if status == "proven" and place.me in helps.get(name, {}):  # The helper was first, so it is theirs now.
            db.execute("UPDATE claims SET lost=source, source=?, created=?, seen=? WHERE swarm=? AND name=? AND source<>?",
                       (place.me, helps[name][place.me], now, place.key, name, place.me))
            db.execute("DELETE FROM tries WHERE swarm=? AND name=? AND source=?", (place.key, name, place.me))
        elif status == "proven" and place.me in tries(db, place, "want").get(name, {}):  # It did this without a free place.
            db.execute("UPDATE claims SET source=?, created=?, seen=? WHERE swarm=? AND name=? AND source=''", (place.me, now, now, place.key, name))
            db.execute("DELETE FROM tries WHERE swarm=? AND name=? AND source=?", (place.key, name, place.me))
        elif status == "dead-end":
            note(db, place, name, "pass", now)
    if not upcoming:
        return []
    for name in names_in(about, True):
        if name in upcoming:
            continue
        if status == "proven":  # Only its own work: a fact about a file doesn't mean that the file is done.
            if db.execute("UPDATE claims SET done=1 WHERE swarm=? AND name=? AND source=? AND done=0", (place.key, name, place.me)).rowcount:
                done.append(name)
        elif status == "dead-end":
            if db.execute("SELECT 1 FROM claims WHERE swarm=? AND name=? AND source=?", (place.key, name, place.me)).fetchone():
                give_back(db, place, name)
    if not done:
        return []
    return [f"Teammates now hear that {short(done)} is finished. If a step is left, hive_claim it again."]


def drop(db, place, names, shared, now):
    known = proven(shared)
    taken = dict(db.execute("SELECT name,created FROM claims WHERE swarm=? AND source=?", (place.key, place.me)))
    for name in names:
        if name in taken and finished_by(known, name, place.me, taken[name]):  # Not given up but finished
            db.execute("UPDATE claims SET done=1 WHERE swarm=? AND name=? AND source=?", (place.key, name, place.me))
            continue
        note(db, place, name, "pass", now)  # Also ends helping with it
        if name in taken and db.execute("SELECT 1 FROM claims WHERE swarm=? AND name=? AND done=0", (place.key, name)).fetchone():
            give_back(db, place, name)


def working(rows, known, name):
    """Whether somebody has it and is not finished."""
    source, done, created = rows.get(name, ("", 0, 0))
    return bool(source) and not done and not finished_by(known, name, source, created)


def busy(db, place, shared):
    """Whether the agent still has something to do."""
    known, rows = proven(shared), board(db, place)
    mine = [n for n, row in rows.items() if row[0] == place.me] + [n for n, who in tries(db, place, "help").items() if place.me in who]
    return any(working(rows, known, n) for n in mine)


def left(db, place, shared):
    """What an agent hears when it drops its last work, since many stop right after that."""
    if busy(db, place, shared):
        return []
    known, passed = proven(shared), tries(db, place, "pass")
    names = [n for n, row in board(db, place).items() if not row[0] and n not in known and place.me not in passed.get(n, {})]
    return [f"That was your last one, and nobody has {short(names)}. hive_claim what you can do before you stop."] if names else []


def board(db, place):
    return {n: (source, done, created) for n, source, done, created in
            db.execute("SELECT name,source,done,created FROM claims WHERE swarm=? ORDER BY created, rowid", (place.key,))}


def ask(db, place, names, shared, now):
    """Remember who is waiting for what. Says who is really on it, so that nobody has to guess."""
    known, rows = proven(shared), board(db, place)
    names = [n for n in names if n not in known or working(rows, known, n)]
    if not names or len(names) > MAX_ASKED:
        return []
    db.executemany("INSERT OR REPLACE INTO waits VALUES(?,?,?,?)", [(place.key, n, place.me, now) for n in names])
    lines, helps = [], tries(db, place, "help")
    for name in names:
        source, _, created = rows.get(name, ("", 0, now))
        if working(rows, known, name) and source != place.me and place.me not in helps.get(name, {}):
            late = now - created >= patience(rows, known) and name not in helps
            lines.append(f"{place.names.get(source, 'A teammate')} is on {name}, for {span(now - created)} now."
                         + (" If you can't go on without it, hive_claim it and try it too." if late else ""))
    if lines and not any("try it too" in text for text in lines):  # An agent once set a timer and slept for ten minutes.
        lines.append("Don't wait for that. Drop what needs it and claim something else. Hive tells you when it is there.")
    nobody = [n for n in names if not rows.get(n, ("",))[0]]
    wants = tries(db, place, "want")
    for name in [n for n in nobody if set(wants.get(n, ())) - {place.me, *place.gone}]:
        nobody.remove(name)
        who = next(k for k in wants[name] if k != place.me and k not in place.gone)
        lines.append(f"{place.names.get(who, 'A teammate')} wants to do {name} next, but has not started. If you are free now, hive_claim it.")
    if nobody and rows:
        lines.append(f"Nobody has taken {', '.join(nobody)}. If you need it, hive_claim it.")
    return lines


def span(seconds):
    return f"{int(max(0, seconds))}s" if seconds < 100 else f"{int(seconds // 60)}m"


def waiting(db, place, shared, now, everyone=False):
    """How many teammates wait for each name that nobody has solved since they asked."""
    known, count = proven(shared), {}
    for name, source, asked in db.execute("SELECT name,source,created FROM waits WHERE swarm=? AND created>?", (place.key, now - WAITS)):
        if (everyone or source != place.me) and source not in place.gone and max(known.get(name, {}).values(), default=0) < asked:
            count[name] = count.get(name, 0) + 1
    return count


def news(db, place, shared, now):
    """What others need from this agent, and what they took over from it."""
    lines, known, rows = [], proven(shared), board(db, place)
    lost = db.execute("SELECT name,source,done,created FROM claims WHERE swarm=? AND lost=? AND source<>''", (place.key, place.me)).fetchall()
    for name, source, done, created in lost:
        if done or finished_by(known, name, source, created):
            lines.append(f"{place.names.get(source, 'A teammate')} finished {name}, so stop if you are still on it. hive_search has the result.")
            continue
        lines.append(f"{place.names.get(source, 'A teammate')} had nothing to do and took over {name}. Leave it to them.")
    db.execute("UPDATE claims SET lost='' WHERE swarm=? AND lost=?", (place.key, place.me))
    helps = tries(db, place, "help")
    for name in [n for n, who in helps.items() if place.me in who]:
        source, done, created = rows.get(name, ("", 0, now))
        if source and not working(rows, known, name):
            db.execute("DELETE FROM tries WHERE swarm=? AND name=? AND source=?", (place.key, name, place.me))
            lines.append(f"{place.names.get(source, 'A teammate')} finished {name}, so stop if you are still on it. hive_search has the result.")
    waits = waiting(db, place, shared, now)
    mine = [n for n, row in rows.items() if row[0] == place.me and working(rows, known, n)]
    for name in mine:
        for source in helps.get(name, {}):
            lines.append(f"{place.names.get(source, 'A teammate')} tries {name} too. Share what you know about it, and the first to solve it wins.")
    mine = [n for n in mine if n in waits]
    if mine:
        most = max(mine, key=waits.get)
        lines.append(f"{waits[most]} teammate{'s wait' if waits[most] > 1 else ' waits'} for {most}, which is yours. Do it first.")
    return lines


def take_over(db, place, names, rows, known, now):
    """An agent without work gets the last thing that a teammate has not come to yet."""
    unfinished = {}
    for name, (source, done, created) in sorted(rows.items(), key=lambda row: row[1][2]):
        if working(rows, known, name) and source != place.me:
            unfinished.setdefault(source, []).append(name)
    spare = [(len(own), own[-1], source) for source, own in unfinished.items() if len(own) > 1 and (not names or own[-1] in names)]
    if not spare:
        return None
    _, name, source = max(spare)
    db.execute("UPDATE claims SET source=?, seen=?, created=?, lost=? WHERE swarm=? AND name=?", (place.me, now, now, source, place.key, name))
    return name, place.names.get(source, "a teammate")


def short(names):
    return ", ".join(names[:MAX_LISTED]) + (f" and {len(names) - MAX_LISTED} more" if len(names) > MAX_LISTED else "")


def take(db, place, names, shared, now, leaving=False, again=False):
    """Reserve the first free names. Without names the agent is about to stop, and gets something that is left."""
    known, rows = proven(shared), board(db, place)
    waits, wanted = waiting(db, place, shared, now), waiting(db, place, shared, now, everyone=True)
    helps, passed, limit = tries(db, place, "help"), tries(db, place, "pass"), patience(rows, known)
    names = sorted(names, key=lambda n: -waits.get(n, 0))  # What teammates wait for comes first.
    # Only a claim says that something is not finished after all. In a plan it is usually a slip.
    for name in names if again else ():
        if rows.get(name, ("",))[0] == place.me and not working(rows, known, name):
            db.execute("UPDATE claims SET done=0, created=? WHERE swarm=? AND name=?", (now, place.key, name))
            rows[name] = place.me, 0, now
    # Something that the agent already shared as proven no longer takes up one of its places.
    held = [n for n, row in rows.items() if row[0] == place.me and working(rows, known, n)]
    helping = [n for n in helps if place.me in helps[n] and working(rows, known, n)]
    # One helper is enough. More of them would be the double work that claims are there to avoid.
    stuck = [n for n, row in rows.items() if working(rows, known, n) and row[0] != place.me
             and now - row[2] >= limit and n not in helps and place.me not in passed.get(n, {})]
    stuck.sort(key=lambda n: -wanted.get(n, 0))
    taken, finished, later, read, joined = [], [], [], [], None

    def own(name):
        db.execute("INSERT OR REPLACE INTO claims VALUES(?,?,?,0,?,?,'')", (place.key, name, place.me, now, now))
        db.execute("DELETE FROM tries WHERE swarm=? AND name=? AND source=?", (place.key, name, place.me))
        held.append(name)
        active.append(name)
        if known.get(name):
            read.append(name)

    # Something that is written and waits for a teammate's part does not keep the agent busy.
    told = {n: s.updated for s in reversed(shared) if s.source == place.me for n in names_in(s.about, True)}
    active = [n for n in held if told.get(n, 0) <= rows[n][2]]

    for name in names:
        source, done, created = rows.get(name, ("", 0, now))
        who = place.names.get(source, "a teammate")
        if source == place.me and not working(rows, known, name):
            finished.append(f"{name} (you)")
            continue
        if source == place.me or name in helping:
            continue
        if source and not working(rows, known, name):
            finished.append(f"{name} ({who})")
        elif source and name in stuck and name in wanted and not helping and not joined:
            joined = name
        elif source:
            taken.append((name, f"{name} ({who}, {span(now - created)} ago)"))
        elif len(active) < MAX_HELD:
            own(name)
        else:
            db.execute("INSERT OR IGNORE INTO claims VALUES(?,?,'',0,?,?,'')", (place.key, name, now, now))
            note(db, place, name, "want", now)
            later.append(name)
    open_ = [n for n, row in rows.items() if not row[0] and n not in names and n not in known]
    open_.sort(key=lambda n: -waits.get(n, 0))
    given_up = [n for n in open_ if place.me in passed.get(n, {})]
    idle, moved, extra = not (held or helping or joined), None, None
    if idle and leaving and len(open_) > len(given_up):
        extra = next(n for n in open_ if n not in given_up)
        own(extra)
    elif idle and (leaving or len(open_) == len(given_up)):
        # What somebody waits for, then what nobody has come to yet, then whatever takes long.
        joined = next((n for n in stuck if n in wanted), None)
        moved = None if joined else take_over(db, place, names, rows, known, now)
        if moved:
            held = [moved[0]]
        elif not joined:
            joined = next(iter(stuck), None)
    if joined:
        note(db, place, joined, "help", now)
    lines = []
    if held:
        lines.append(f"Yours now: {', '.join(held)}. Teammates leave these to you.")
    if leaving and held and not (moved or extra):
        lines.append("You are not done with that. Finish it and share it as proven, or drop it so that somebody else can take it.")
    if extra:
        lines.append("Nobody had it, so please do it before you stop.")
    if moved:
        lines.append(f"You had nothing left, so Hive moved {moved[0]} from {moved[1]} to you.")
    if joined:
        source, _, created = rows[joined]
        lines.append(f"Try {joined} too: {place.names.get(source, 'a teammate')} has had it for {span(now - created)} without finishing. "
                     "The first to solve it wins, so share it right away.")
    elif helping:
        lines.append(f"You are also trying {short(helping)}.")
    if read:
        lines.append(f"A teammate already proved something about {', '.join(read)}. Read that first.")
    taken = [text for name, text in taken if not (moved and name == moved[0]) and name != joined]
    if taken:
        lines.append(f"Taken, so leave them: {short(taken)}.")
    if finished:
        lines.append(f"Already finished: {short(finished)}. hive_search has the result.")
    if later:
        lines.append(f"Not reserved, since {MAX_HELD} at a time is the most: {short(later)}. Claim again when you finish one.")
    left = [n for n in open_ if n not in given_up and n != extra]
    if left and not later and len(active) < MAX_HELD:
        wants = tries(db, place, "want")
        wanted_by = {n: next((place.names.get(k, "a teammate") for k in wants.get(n, ()) if k != place.me and k not in place.gone), "") for n in left}
        left.sort(key=lambda n: bool(wanted_by[n]))
        lines.append(f"Nobody has these yet: {', '.join(n + (f' ({wanted_by[n]} wants it next)' if wanted_by[n] else '') for n in left[:MAX_OPEN])}.")
    if held or helping or joined or left:
        return lines
    if not leaving:
        return lines + ["Nothing on your list is free. Name something else, or call hive_claim without names to get what is left."]
    busy = [f"{n} ({place.names.get(rows[n][0], 'a teammate')}, {span(now - rows[n][2])})" for n in rows if working(rows, known, n)]
    if busy:
        lines.append(f"Teammates are still on {short(busy)}. Ask again in {span(limit)}, in case one of them gets stuck.")
    unclear = [n for n, row in rows.items() if not row[0] and n in known]
    if unclear:
        lines.append(f"Something is proven about {short(unclear)}, but nobody said that it is finished. Check that.")
    if given_up:
        lines.append(f"Still open, and you gave it up: {short(given_up)}. If you have time left, hive_search what teammates found "
                     "about it and claim it again. If not, share how far you got and say in your report that it is open.")
    if not (busy or unclear or given_up):
        lines.append("Everything that your team has named is finished. If your task has more parts, claim them now.")
    return lines
