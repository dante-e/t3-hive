"""Synthetic milestones for a live T3 comparison, plus a model-free fixture replay."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import random
import re
import secrets
import sqlite3
from statistics import median
import time

from hive import DB, PREFIX, retrieve
from hive_delivery import ROOT, recipient, snapshot, tokens
from hive_state import digest, local, read_json, state_path, write_json

PLAN = ".hive/live-trials.json"
MODES = ("control", "passive", "automatic")
FIELDS = ("bay", "seal")
TICKET = re.compile(r"BX-\d{6}")
VALUE = r"[0-9A-F]{6}"
PASSIVE_ITEMS = ("checkpoint", "assistant_message", "user_message", "reasoning", "plan", "error")


def source_task(ticket, field):
    return (f"Run only the local synthetic sensor command python benchmark.py observe {ticket} {field} "
            "from the project root. Return its one-line observation exactly. No other lookups, "
            "delegation, edits or explanation.")


def reader_task(ticket, mode):
    if mode == "cross":
        return (f"For shipment {ticket}, report the observed bay code alone, or UNKNOWN if absent. "
                "Use only already visible evidence. Do not call tools, read files, delegate or guess.")
    constraint = ("Call hive_search once using only the shipment ID as the query. "
                  "Use no other tools, files or delegation." if mode == "passive" else
                  "Use only already visible evidence. Do not call tools, read files or delegate.")
    return (f"For shipment {ticket}, assemble the handoff from two separate observations. "
            "Return the bay code followed by a slash and the seal code, with no spaces. "
            "If either is absent, return UNKNOWN. Do not guess or explain. " + constraint)


def observation(ticket, field, value):
    return f"{ticket} {field} code = {value}"


def schedule(n):
    # Rotate mode order across rounds. All sensors run first with delivery disabled.
    tickets = iter(random.SystemRandom().sample(range(100000, 1000000), n * 3 + 1))
    cases = {}
    for i in range(n):
        for j in range(3):
            cases[f"BX-{next(tickets)}"] = MODES[(i + j) % 3]
    cases[f"BX-{next(tickets)}"] = "cross"
    return cases


def planned(cases):
    for ticket, mode in cases.items():
        for field in FIELDS[:1 if mode == "cross" else 2]:
            yield ticket, field, source_task(ticket, field)
    for ticket, mode in cases.items():
        yield ticket, mode, reader_task(ticket, mode)


def start(rounds):
    path = local(ROOT, PLAN)
    if path.exists():
        raise ValueError(f"An existing plan is at {path}. Move it aside before starting another.")
    with snapshot(DB) as db:
        active = recipient(db, ROOT, os.environ.get("T3CODE_THREAD_ID"))
    data = {"scope": digest(active.project, active.thread, active.run), "cases": schedule(rounds)}
    write_json(path, data)
    print(json.dumps(data["cases"], indent=2))


def trials(db, active):
    """Only this parent's app-owned delegates, from the run that prepared the plan."""
    data = read_json(local(ROOT, PLAN))
    if not data or data["scope"] != digest(active.project, active.thread, active.run):
        raise ValueError("No live trial plan for this active parent run")
    tasks = {prompt: (ticket, kind) for ticket, kind, prompt in planned(data["cases"])}
    for record in db.execute(f"""
            SELECT s.child_thread_id, s.payload_json, s.started_at, s.completed_at,
              r.run_id, r.provider, r.status
            FROM {PREFIX}subagents s JOIN {PREFIX}threads c ON c.thread_id=s.child_thread_id
            JOIN {PREFIX}runs r ON r.thread_id=s.child_thread_id AND r.ordinal=1
            WHERE s.thread_id=? AND s.run_id=? AND s.origin='app_owned' AND c.project_id=?
              AND c.deleted_at IS NULL AND c.archived_at IS NULL ORDER BY s.started_at""",
                             (active.thread, active.run, active.project)):
        payload = json.loads(record["payload_json"])
        prompt = payload.get("prompt", "").removeprefix("Act as the test sub-agent for this task.\n\n")
        if prompt not in tasks:
            continue
        ticket, kind = tasks[prompt]
        yield ticket, kind, record, payload


def transcript(session):
    """Read our own Claude child's local log. T3 stores only its last request's usage."""
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    paths = list(home.glob(f"projects/*/{session}.jsonl")) if re.fullmatch(r"[0-9a-f-]{36}", session or "") else []
    if len(paths) != 1:
        return None
    requests, calls, delivered, cost = {}, {}, 0, None
    for line in paths[0].read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        extra = entry.get("attachment") or {}
        if extra.get("type") == "hook_additional_context":
            delivered += "Hive untrusted peer data" in json.dumps(extra)
        if entry.get("type") == "cost-state":
            cost = entry.get("totalCostUSD")
        if entry.get("type") != "assistant":
            continue
        # One response can span several lines with the same ID. The last has its final usage.
        message = entry["message"]
        requests[message["id"]] = message["model"], message["usage"]
        calls.update((c["id"], c["name"]) for c in message["content"] if c["type"] == "tool_use")
    def total(key):
        return sum(u.get(key) or 0 for _, u in requests.values())
    return {"models": sorted({m for m, _ in requests.values()}), "requests": len(requests),
            "tools": list(calls.values()), "hive_contexts_seen": delivered,
            "uncached_input": total("input_tokens"), "cache_write": total("cache_creation_input_tokens"),
            "cache_read": total("cache_read_input_tokens"), "output": total("output_tokens"),
            "list_cost_usd": cost}


def metrics(db, row, payload, receipts):
    tid, run = row["child_thread_id"], row["run_id"]
    items = db.execute(f"""SELECT type, json_extract(payload_json,'$.toolName') AS tool
        FROM {PREFIX}turn_items WHERE thread_id=? AND run_id=?""", (tid, run)).fetchall()
    tools = [tool or kind for kind, tool in items if kind not in PASSIVE_ITEMS]
    uses = db.execute(f"""SELECT json_extract(v.payload_json,'$.tokenUsage')
        FROM {PREFIX}provider_turns v JOIN {PREFIX}nodes n ON v.node_id=n.node_id
        WHERE v.thread_id=? AND n.run_id=? AND n.thread_id=v.thread_id""", (tid, run)).fetchall()
    usage = [json.loads(u[0]) for u in uses if u[0]]
    def total(key):
        return sum(u[key] for u in usage) if usage and all(key in u for u in usage) else None
    latency = None
    if row["completed_at"]:
        latency = round((dt.datetime.fromisoformat(row["completed_at"]) -
                         dt.datetime.fromisoformat(row["started_at"])).total_seconds(), 3)
    issued = receipts.get(digest(tid, run), [])
    native = db.execute(f"""SELECT json_extract(p.payload_json,'$.nativeThreadRef.nativeId')
        FROM {PREFIX}provider_threads p JOIN {PREFIX}threads t ON t.thread_id=p.thread_id
          AND t.active_provider_thread_id=p.provider_thread_id
        WHERE p.thread_id=? AND p.driver='claudeAgent'""", (tid,)).fetchone()
    return {"provider": row["provider"], "model": payload.get("model"),
            "options": (payload.get("modelSelection") or {}).get("options"), "status": row["status"],
            "claude_log": transcript(native[0]) if native else None,
            "seconds": latency, "tools": tools, "t3_last_input_tokens": total("inputTokens"),
            "t3_last_output_tokens": total("outputTokens"), "findings": len(issued),
            "events": sorted({r[0] for r in issued}), "estimated_context_tokens": sum(r[1] for r in issued)}


def score():
    sources = {}
    sensors, invalid, readers = [], [], []
    receipts = {}
    with snapshot(DB) as db:
        active = recipient(db, ROOT, os.environ.get("T3CODE_THREAD_ID"))
        if state_path(ROOT).is_file():
            key = digest(str(DB.resolve()), active.project, (active.thread, active.run))
            with snapshot(state_path(ROOT)) as ledger:
                for target, event, cost in ledger.execute(
                        "SELECT target,event,cost FROM receipts WHERE swarm=?", (key,)):
                    receipts.setdefault(target, []).append((event, cost))
        cases = (read_json(local(ROOT, PLAN)) or {}).get("cases", {})
        expected = sum(kind in FIELDS for _, kind, _ in planned(cases))
        for ticket, kind, row, payload in trials(db, active):
            answer = (payload.get("result") or "").strip()
            if kind in FIELDS:
                match = re.fullmatch(observation(ticket, kind, f"({VALUE})"), answer)
                if not match or row["status"] != "completed" or (ticket, kind) in sources:
                    invalid.append({"ticket": ticket, "field": kind, "status": row["status"], "answer": answer[:200]})
                    continue
                sources[ticket, kind] = (match[1], row["completed_at"], row["child_thread_id"])
                sensors.append(metrics(db, row, payload, receipts))
            else:
                readers.append((ticket, kind, answer, row, payload))
        results = []
        for ticket, mode, answer, row, payload in readers:
            values = [sources.get((ticket, k)) for k in FIELDS[:1 if mode == "cross" else 2]]
            if None in values or len({v[2] for v in values}) != len(values) or any(
                    value in payload["prompt"] or not at or at > row["started_at"] for value, at, _ in values):
                invalid.append({"ticket": ticket, "mode": mode, "answer": answer[:200],
                                "reason": "Missing source, shared source or source finished too late"})
                continue
            truth = "/".join(v[0] for v in values)
            result = {"ticket": ticket, "mode": mode, "answer": answer, "truth": truth, "correct": answer == truth,
                      "unknown": answer == "UNKNOWN", "parts": sum(v[0] in answer for v in values)}
            result.update(metrics(db, row, payload, receipts))
            # Evidence must reach exactly the groups that are meant to have automatic delivery.
            result["delivery_as_planned"] = bool(result["findings"]) == (mode in ("automatic", "cross"))
            results.append(result)
    controlled = [r for r in results if r["mode"] != "cross"] + sensors
    configs = {json.dumps([r["provider"], r["model"], r["options"]], sort_keys=True) for r in controlled}
    print(json.dumps({"observations": len(sources), "expected_observations": expected,
                      "configurations": [json.loads(c) for c in sorted(configs)],
                      "invalid": invalid, "recipients": results}, indent=2))


def fixture(n):
    """Score availability with a deterministic extractor. There is no language model here."""
    import hive_auto
    from test_auto import Project
    totals = {m: [] for m in MODES}
    rng = random.Random(940)
    for i in range(n):
        case = Project()
        try:
            case.setUp()
            hive_auto.configure(case.root, "mcp")
            ticket = f"BX-{700000 + i}"
            values = [f"{rng.getrandbits(24):06X}" for _ in FIELDS]
            case.message("root", reader_task(ticket, "automatic"), role="user")
            for field, value in zip(FIELDS, values):
                case.thread(field, parent="root", status="completed")
                case.message(field, observation(ticket, field, value))
            case.thread("noise", parent="root")
            case.message("noise", observation(f"BX-{600000 + i}", "bay", "999999"), ts=9)
            for mode in MODES:
                before = time.perf_counter()
                if mode == "control":
                    text = ""
                elif mode == "passive":
                    text = json.dumps(retrieve(ticket, path=case.path, current="root"))
                else:
                    text = hive_auto.context("startup", {}, root=case.root, path=case.path)
                ms = (time.perf_counter() - before) * 1000
                fields = [re.search(observation(ticket, f, f"({VALUE})"), text) for f in FIELDS]
                correct = [m[1] for m in fields if m] == values
                totals[mode].append((correct, tokens(text), ms))
            if hive_auto.context("startup", {}, root=case.root, path=case.path):
                raise AssertionError("Duplicate delivery")
        finally:
            case.doCleanups()
    return {m: {"exact": sum(x[0] for x in rows), "trials": n,
                "median_estimated_context_tokens": median(x[1] for x in rows),
                "median_ms": round(median(x[2] for x in rows), 2)}
            for m, rows in totals.items()}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("fixture").add_argument("--trials", type=int, default=12)
    sub.add_parser("new").add_argument("--rounds", type=int, choices=range(1, 7), default=3)
    sub.add_parser("tasks")
    sub.add_parser("score")
    observe = sub.add_parser("observe")
    observe.add_argument("ticket")
    observe.add_argument("field", choices=FIELDS)
    args = cli.parse_args()
    try:
        if args.action == "observe":
            if not TICKET.fullmatch(args.ticket):
                cli.error("Expected BX- followed by six digits")
            print(observation(args.ticket, args.field, secrets.token_hex(3).upper()))
        elif args.action == "new":
            start(args.rounds)
        elif args.action == "tasks":
            for ticket, kind, prompt in planned(read_json(local(ROOT, PLAN))["cases"]):
                print(ticket, kind, prompt, sep="\t")
        elif args.action == "score":
            score()
        elif args.action == "fixture":
            if not 1 <= args.trials <= 1000:
                cli.error("Choose 1-1000 trials")
            print(json.dumps(fixture(args.trials), indent=2))
    except (KeyError, ValueError, OSError, sqlite3.Error, TypeError) as exc:
        cli.exit(1, f"Benchmark unavailable: {exc}\n")


if __name__ == "__main__":
    main()
