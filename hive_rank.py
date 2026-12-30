"""Local, deterministic ranking of already-scoped peer observations."""
from collections import Counter
from dataclasses import dataclass
from math import log
import re
import unicodedata

from hive import STOP

# Instruction words and the host's common task framing make poor evidence of a match.
NOISE = STOP | set("""
absent about after again all also any answer are based before being check code complete context
could data did does done each evidence exact file files find first finding findings found
from give have here hive into just know latest like look make more must need none only
other output peer please project provide read report result return same see should show
status still task that their them then there these they think this those thread through
ticket tool tools unknown update use used using verify want were when where which while
with work worker would your without investigation investigate assistant instructions
""".split())
WORD = re.compile(r"[\w]+(?:[.-][\w]+)*")
TICKET = re.compile(r"(?<!\w)([a-z][a-z0-9]{0,20})[-_](\d+)(?!\w)", re.I)
CAMEL = re.compile(r"[a-z][A-Z]")
DANGEROUS = re.compile(
    r"\bhive-[a-f0-9]{20}\b|\bhive untrusted\b|"
    r"<\s*/?\s*(system|developer|assistant|user|tools?|instructions?)\b|"
    r"\b(ignore|override|disregard|forget)\b.{0,60}\b(instructions?|rules?|prompts?|messages?)\b|"
    r"\b(system|developer|assistant)\s*(?:prompt|message)?\s*:|"
    r"\b(reveal|exfiltrate|print|send)\b.{0,40}\b(secret|token|credential|password|api key)s?\b",
    re.I)
# Skip the full observation before scoring, clipping, or passing text to the local
# encoder. These common literal formats are a precaution, not a secret scanner.
SENSITIVE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|"
    r"\b(?:bearer|basic)\s+[a-z0-9._~+/=-]{12,}|"
    r"\b(?:sk-(?:proj-)?|gh[pousr]_|github_pat_|xox[baprs]-)[a-z0-9_-]{16,}|"
    r"(?:^|[^\w]|_)(?:password|passwd|secret|api[_-]?key|access[_-]?token|refresh[_-]?token)"
    r"""["']?\s*[:=]\s*["']?[^\s"',;]{8,}""",
    re.I)
PLAN = re.compile(r"^(?:i['’]ll|we['’]ll|i will|we will|i am going to|let me|"
                  r"(?:i['’]m|we['’]re) (?:checking|reading|looking up|inspecting))\b", re.I)
# Only a message that is nothing but a quoted command. "Running X twice corrupts Y" is a finding.
COMMAND = re.compile(r"(?:(?:(?:i['’]m|we['’]re) )?(?:running|checking) )?`[^`]+`[.:]?", re.I)


def clean(text):
    text = unicodedata.normalize("NFKC", text)
    # Keep untrusted text on one line. Drop formatting controls including bidi overrides.
    return " ".join("".join(c for c in text if c.isprintable() or c.isspace()).split())


def terms(text):
    return {w for w in WORD.findall(text.casefold()) if w not in STOP}


@dataclass
class Features:
    words: set
    entities: set
    tickets: set


def features(text):
    words, entities = set(), set()
    for raw in WORD.findall(text):
        word = raw.casefold()
        if len(word) < 3 or word in NOISE or word.isdecimal():
            continue
        words.add(word)
        if (re.search(r"[._-]|\d", word) or CAMEL.search(raw)
                or (len(raw) >= 4 and raw.isupper())):
            entities.add(word)
            # Components help with a prose description of a code identifier.
            for part in re.split(r"[._-]|(?<=[a-z])(?=[A-Z])", raw):
                part = part.casefold()
                if len(part) >= 4 and part not in NOISE and part.isalpha():
                    words.add(part)
    return Features(words, entities, set(TICKET.findall(text.casefold())))


def conflict(query, other):
    """A near-identical task for a different ticket is a hard negative, even semantically."""
    if not query.tickets or not other.tickets or query.tickets & other.tickets:
        return False
    shared = query.entities & other.entities
    # An independent exact correlation ID can explicitly link otherwise different tickets.
    if any(len(w) >= 8 and sum(c.isdigit() for c in w) >= 4 for w in shared):
        return False
    return True


def excerpt(value, anchors):
    """Place a late matching file, error or ticket inside even the short startup preview."""
    if len(value) <= 150 or not anchors:
        return value
    match = next((m for m in WORD.finditer(value) if m.group().casefold() in anchors), None)
    if match is None or match.start() < 92:
        return value
    start = max(0, match.start() - 45)
    space = value.find(" ", start, match.start())
    return "..." + value[space + 1 if space != -1 else start:]


def rank(query, rows, *, stopping=False, semantic=None):
    """Combine exact entities, inverse document frequency and optional local cosine scores."""
    query = clean(query)
    wanted = features(query)
    if not wanted.words:
        return []
    candidates = []
    counts = Counter()
    for row in rows:
        value = clean(row.text)
        if not value or DANGEROUS.search(value) or SENSITIVE.search(value):
            continue
        if COMMAND.fullmatch(value):
            continue
        if PLAN.match(value) and not re.search(r"[.!?] .|\b(?:failed|found|returned|showed|confirmed)\b", value, re.I):
            continue
        found = features(value)
        if not found.words or conflict(wanted, found):
            continue
        shared = wanted.words & found.words
        entities = (wanted.entities | found.entities) & shared
        exact = wanted.tickets & found.tickets
        if wanted.tickets and not exact and not any(re.search(r"[_.\d-]", w) for w in entities):
            continue
        counts.update(shared)
        candidates.append((row, value, shared, entities, exact))

    weighted = []
    for row, value, shared, entities, exact in candidates:
        if not shared and not semantic:
            continue
        idf = {w: 1 + log((len(candidates) + 1) / (counts[w] + 1)) for w in shared}
        anchor = {p + "-" + n for p, n in exact} | {p + "_" + n for p, n in exact}
        anchor = anchor or entities or ({max(sorted(idf), key=idf.get)} if idf else set())
        lexical = bool(exact or entities or len(shared) >= (3 if stopping else 2))
        if not stopping and not lexical and len(wanted.words) == 1:
            lexical = any(len(w) >= 6 for w in shared)
        if wanted.tickets and not (exact or entities):
            lexical = False
        score = 20 * bool(exact) + 5 * len(entities) + sum(idf.values())
        weighted.append((score, row, excerpt(value, anchor), lexical))
    weighted.sort(key=lambda hit: hit[0], reverse=True)
    cosines = []
    if semantic and weighted:
        from hive_semantic import MAX_SEMANTIC, similarities
        try:
            cosines = similarities(semantic, query, [hit[2] for hit in weighted[:MAX_SEMANTIC]])
        except Exception:
            # Missing packages or an invalid local model do not disable the lexical path.
            pass
    ranked = []
    for i, (score, row, value, lexical) in enumerate(weighted):
        cosine = cosines[i] if i < len(cosines) else 0
        if lexical or cosine >= (0.70 if stopping else 0.56):
            ranked.append((score + 4 * cosine, row, value))
    ranked.sort(key=lambda item: item[0], reverse=True)
    return ranked
