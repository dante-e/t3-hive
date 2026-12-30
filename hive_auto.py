"""Project opt-in, Codex command hooks and per-process MCP startup context."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shlex
import shutil
import sqlite3
import subprocess
import sys
import threading
import time

from hive_delivery import DB, ROOT, deliver, native_adapter, recipient, snapshot, swarm, task
from hive_state import CONFIG, local, purge, read_json, script_args, write_json

EVENTS = ("UserPromptSubmit", "PostToolUse", "Stop")
MAX_INPUT = 1024 * 1024


def hook_command(root):
    # Use the installing Python, including a venv, even in a desktop host with a different PATH.
    python = os.path.abspath(sys.executable)
    scripts = script_args(root, "hive.py")
    if os.name == "nt":
        if any(c in python + "".join(scripts) for c in '"%!\r\n$' + chr(96)):
            raise ValueError("Move Hive and Python to Windows paths without shell expansion characters")
        if any(c in python for c in " ()&^'"):
            # PowerShell and cmd both accept an unquoted executable name followed by this command.
            quote = lambda s: "'" + s.replace("'", "''") + "'"
            args = " ".join(quote(s) for s in [python, *scripts])
            return f'powershell.exe -NoProfile -NonInteractive -Command "& {args} auto hook"'
        args = " ".join(f'"{s}"' for s in scripts)
        return f'{python} {args} auto hook'
    return shlex.join([python, *scripts, "auto", "hook"])


def edit_hooks(root, previous, new):
    """Remove only the exact groups we installed. Leave other handlers alone."""
    old = previous.get("installed", {})
    if not old and not new:
        return {}
    path = local(root, ".codex/hooks.json")
    data = read_json(path, {})
    original = previous.get("original") or {
        "created": not path.exists(), "section": "hooks" in data,
        "empty": [key for key, val in data.get("hooks", {}).items() if val == []]}
    groups = data.setdefault("hooks", {})
    if not isinstance(groups, dict):
        raise ValueError("Expected a hooks object in .codex/hooks.json")
    for event, group in old.items():
        entries = groups.get(event, [])
        if not isinstance(entries, list) or entries.count(group) != 1:
            if path.exists():
                raise ValueError(f"Modified {event} group in {path}. Check before removing")
        else:
            entries.remove(group)
            if not entries and event not in original["empty"]:
                del groups[event]
    for event, group in new.items():
        entries = groups.setdefault(event, [])
        if not isinstance(entries, list) or group in entries:
            raise ValueError(f"Review existing {event} hook groups before installing")
        entries.append(group)
    if not groups and not original["section"]:
        del data["hooks"]
    if not data and original["created"]:
        path.unlink(missing_ok=True)
    elif path.exists() or new:
        write_json(path, data)
    return original if new else {}


def configure(root, via=None, probe=False, stop=True, semantic=None):
    path = local(root, ".hive/" + CONFIG)
    old = read_json(path, {})
    installed = {}
    if via in ("hooks", "both"):
        command = hook_command(root)
        installed = {e: {"hooks": [{"type": "command", "command": command, "timeout": 3}]}
                     for e in EVENTS if e != "Stop" or stop}
    if not via:
        if old:
            # Leave enough information to retry removal after a user edit.
            write_json(path, {**old, "via": "disabled"})
            edit_hooks(root, old, {})
            path.unlink(missing_ok=True)
        return
    if semantic:
        semantic = str(Path(semantic).expanduser().resolve())
        try:
            from hive_semantic import check
            check(semantic)
        except Exception as exc:
            raise ValueError(f"Cannot use local semantic model with {sys.executable}: {exc}") from exc
    original = edit_hooks(root, old, installed)
    write_json(path, {"via": via, "probe": probe, "stop": stop, "semantic": semantic,
                      "installed": installed, "original": original})


def probe(root, event, current, session=None, path=DB):
    """A fresh value is generated only inside the invoked transport, never in the task."""
    marker = "HIVE-" + secrets.token_hex(10)
    entry = {"event": event, "marker": marker, "time": int(time.time()), "t3_env": bool(current)}
    try:
        with snapshot(path) as db:
            match = recipient(db, root, current, session)
        entry["recipient"] = hashlib.sha256(match.thread.encode()).hexdigest()[:16]
    except (ValueError, sqlite3.Error, OSError) as exc:
        entry["unresolved"] = str(exc)
    write_json(local(root, f".hive/probe-{event}.json"), entry)
    if event == "Stop" or (event == "startup" and "unresolved" in entry):
        return ""
    return "Hive diagnostic marker " + marker


def context(event, payload, *, root=ROOT, path=DB):
    if os.environ.get("HIVE_DISABLED") == "1":
        return ""
    config = read_json(local(root, ".hive/" + CONFIG))
    transport = "mcp" if event == "startup" else "hooks"
    if not config or config["via"] not in (transport, "both"):
        return ""
    current = os.environ.get("T3CODE_THREAD_ID")
    session = None
    if transport == "hooks":
        if event not in EVENTS or event not in config["installed"] or payload.get("agent_id"):
            return ""
        cwd = Path(payload["cwd"])
        if not cwd.is_absolute() or not cwd.resolve().is_relative_to(root):
            return ""
        session = payload["session_id"]
        if not session or not payload.get("turn_id"):
            return ""
    if config["probe"]:
        return probe(root, event, current, session, path)
    query = ""
    if event == "UserPromptSubmit":
        query = payload.get("prompt", "")
    if event == "PostToolUse":
        name = payload.get("tool_name", "")
        if not name or name.startswith(("mcp__hive__", "hive_")):
            return ""
        inputs = payload.get("tool_input")
        if isinstance(inputs, dict):
            # Use only the current operation, never import tool responses into the peer feed.
            query = " ".join(str(inputs.get(k, "")) for k in ("command", "path", "file_path"))
            if "hive.py" in query:
                return ""
    return deliver(current=current, query=query, event=event, session_id=session,
                   turn_id=payload.get("turn_id"), stop_active=payload.get("stop_hook_active", True),
                   root=root, path=path)


def startup():
    # An invalid opt-in, inaccessible DB or old projection must never break passive MCP.
    try:
        return context("startup", {})
    except Exception:
        return ""


def hook():
    try:
        data = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(data) > MAX_INPUT:
            return
        payload = json.loads(data)
        event = payload["hook_event_name"]
        if event not in EVENTS:
            return
        result = context(event, payload)
        if result:
            if event == "Stop":
                output = {"decision": "block", "reason": result}
            else:
                output = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": result}}
            print(json.dumps(output))
    except Exception:
        # Empty stdout and exit 0 let Codex continue unmodified, including on bad JSON.
        return


def list_hooks(root):
    """Ask a fresh local Codex app-server about discovery. Never set trust or start a turn."""
    exe = shutil.which("codex")
    if not exe:
        raise ValueError("Codex CLI not found")
    init = {"clientInfo": {"name": "hive", "title": "Hive diagnostics", "version": "0.2"},
            "capabilities": {"experimentalApi": True}}
    with subprocess.Popen([exe, "app-server", "--stdio"], cwd=root, encoding="utf-8",
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
        timer = threading.Timer(10, p.kill)
        timer.start()
        try:
            for i, method, params in [(1, "initialize", init), (None, "initialized", {}),
                                      (2, "hooks/list", {"cwds": [str(root)]})]:
                rpc = {"method": method, "params": params}
                if i:
                    rpc["id"] = i
                print(json.dumps(rpc), file=p.stdin, flush=True)
                if not i:
                    continue
                for line in p.stdout:
                    response = json.loads(line)
                    if response.get("id") == i:
                        break
                else:
                    raise ValueError("Codex did not respond")
                if "error" in response:
                    raise ValueError(response["error"]["message"])
            return response["result"]["data"][0]
        finally:
            p.stdin.close()
            p.wait()
            timer.cancel()


def doctor(root, codex=False):
    config = read_json(local(root, ".hive/" + CONFIG), {})
    result = {"via": config.get("via", "disabled"), "probe": config.get("probe", False),
              "database": str(DB), "python": sys.executable,
              "disabled_by_env": os.environ.get("HIVE_DISABLED") == "1",
              "stop": config.get("stop", False), "semantic": config.get("semantic")}
    if config.get("semantic"):
        try:
            from hive_semantic import check
            result["model_check"] = check(config["semantic"])
        except Exception as exc:
            result["model_check"] = f"Lexical fallback. {exc}"
    try:
        with snapshot(DB) as db:
            match = recipient(db, root, os.environ.get("T3CODE_THREAD_ID"))
            result["active_thread"] = True
            result["recipient"] = hashlib.sha256(match.thread.encode()).hexdigest()[:16]
            result["linked_peers"] = len(swarm(db, match)) - 1
            row = task(db, match)
            result["has_task"] = bool(row and row["prompt"])
            if row:
                result["provider"] = row["driver"]
                result["prefer_native"] = native_adapter(root, row["driver"])
    except (ValueError, sqlite3.Error, OSError) as exc:
        result["active_thread"] = str(exc)
    result["last_probes"] = [read_json(p) for p in local(root, ".hive").glob("probe-*.json")]
    if codex:
        data = list_hooks(root)
        commands = [x["hooks"][0]["command"] for x in config.get("installed", {}).values()]
        result["codex_hooks"] = [{k: h.get(k) for k in ("eventName", "enabled", "trustStatus")}
                                 for h in data["hooks"] if h.get("command") in commands]
        result["codex_errors"] = len(data.get("errors", []))
        result["codex_warnings"] = len(data.get("warnings", []))
        if commands and not result["codex_hooks"]:
            result["codex_hint"] = "No Hive command discovered. Check project trust, /hooks and host policy."
    print(json.dumps(result, indent=2))


def main(argv):
    parser = argparse.ArgumentParser(prog="hive.py auto")
    sub = parser.add_subparsers(required=True, dest="action")
    install = sub.add_parser("install")
    install.add_argument("--via", choices=("mcp", "hooks", "both"), default="mcp")
    install.add_argument("--probe", action="store_true", help="send random diagnostic markers only")
    install.add_argument("--no-stop", action="store_true", help="omit the continuation hook")
    install.add_argument("--semantic", metavar="DIR", help="optional local ONNX model and tokenizer directory")
    sub.add_parser("disable")
    sub.add_parser("clean").add_argument("--all", action="store_true")
    sub.add_parser("doctor").add_argument("--codex", action="store_true")
    sub.add_parser("hook")
    args = parser.parse_args(argv)
    try:
        if args.action == "hook":
            hook()
        elif args.action == "doctor":
            doctor(ROOT, args.codex)
        elif args.action == "clean":
            count = purge(ROOT, all_rows=args.all)
            if args.all:
                for event in (*EVENTS, "startup", "claude", "antigravity", "opencode"):
                    local(ROOT, f".hive/probe-{event}.json").unlink(missing_ok=True)
            print(f"Removed {count} delivery receipts.")
        elif args.action == "disable":
            configure(ROOT)
            print("Automatic Hive disabled. Restart existing MCP clients to discard cached instructions.")
        else:
            configure(ROOT, args.via, args.probe, not args.no_stop, args.semantic)
            if args.via != "mcp":
                print("Review the project and each command in Codex /hooks. Hive does not grant trust.")
            if args.via != "hooks":
                print("Start a fresh per-thread Hive MCP server to load these settings.")
    except (ValueError, TypeError, AttributeError, KeyError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"Hive: {exc}\n")
