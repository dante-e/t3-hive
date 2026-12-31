"""Run the shared Hive installation for one explicitly selected T3 project."""
import argparse
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

import hive_state

# Generated hook files that contain this machine's absolute paths.
LOCAL_FILES = (".claude/settings.local.json", ".agents/hooks.json", ".codex/hooks.json",
               ".opencode/plugins/hive.js")


def visible_to_git(root):
    """List generated files that a broad git add in the project would pick up."""
    git = shutil.which("git")
    present = [name for name in LOCAL_FILES if (root / name).is_file()]
    if not git or not present:
        return []
    done = subprocess.run([git, "-C", str(root), "status", "--porcelain", "-z", "--untracked-files=all",
                           "--", *present], capture_output=True, encoding="utf-8", errors="replace")
    return [name for name in present if name in done.stdout] if done.returncode == 0 else []


def switch(root, on):
    """Hive for one project. Off keeps the registration, so that switching back needs no setup."""
    from hive_auto import configure
    from hive_state import CONFIG, local, read_json, write_json
    path = local(root, ".hive/" + CONFIG)
    config = read_json(path, {})
    if on:
        if config.get("via") not in ("mcp", "hooks", "both"):
            configure(root, "mcp")
        if (Path.home() / ".config/opencode").is_dir() and not local(root, ".hive/opencode.json").exists():
            import t3_delivery
            try:  # OpenCode does not say which agent calls a tool. A small plugin does.
                t3_delivery.configure(root, "opencode", enable=True, push=False)
            except ValueError as exc:
                print(f"OpenCode agents cannot use Hive here yet: {exc}", file=sys.stderr)
        entry = {"command": sys.executable, "args": [str(hive_state.SOURCE / "hive_in.py"), str(root), "serve"]}
        print(f"Hive is on for {root}\nRegister this stdio MCP server named hive for the T3 project, if it is not there yet:")
        print(json.dumps(entry, indent=2))
    else:
        configure(root)
        write_json(path, {"via": "disabled", "share": False})
        print(f"Hive is off for {root}")


def main():
    cli = argparse.ArgumentParser(description=__doc__, usage=(
        "%(prog)s ABSOLUTE_PROJECT_FOLDER {on,off,status,share,claim,search,recent,related,serve,host,join,leave,auto,adapters} ..."))
    cli.add_argument("project", type=Path)
    cli.add_argument("command", choices=("on", "off", "status", "share", "claim", "search", "recent", "related",
                                            "serve", "host", "join", "leave", "auto", "adapters"))
    cli.add_argument("rest", nargs=argparse.REMAINDER)
    args = cli.parse_args()
    if not args.project.is_absolute() or not args.project.is_dir():
        cli.error("Specify an existing absolute T3 project root")
    # Resolve once, before loading either entry point. Never import code from the target.
    root = hive_state.PROJECT = args.project.resolve()
    if args.command in ("on", "off"):
        return switch(root, args.command == "on")
    if args.command == "status":
        args.command, args.rest = "auto", ["doctor"]
    script = "t3_delivery.py" if args.command == "adapters" else "hive.py"
    argv = args.rest if args.command == "adapters" else [args.command, *args.rest]
    sys.argv = [str(hive_state.SOURCE / script), *argv]
    try:
        runpy.run_path(sys.argv[0], run_name="__main__")
    finally:
        if args.rest[:1] == ["install"]:
            for name in visible_to_git(root):
                print(f"Keep {name} out of commits. It has paths from this machine.", file=sys.stderr)


if __name__ == "__main__":
    main()
