"""Run the shared Hive installation for one explicitly selected T3 project."""
import argparse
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


def main():
    cli = argparse.ArgumentParser(description=__doc__, usage=(
        "%(prog)s ABSOLUTE_PROJECT_FOLDER {serve,auto,adapters} ..."))
    cli.add_argument("project", type=Path)
    cli.add_argument("command", choices=("serve", "auto", "adapters"))
    cli.add_argument("rest", nargs=argparse.REMAINDER)
    args = cli.parse_args()
    if not args.project.is_absolute() or not args.project.is_dir():
        cli.error("Specify an existing absolute T3 project root")
    # Resolve once, before loading either entry point. Never import code from the target.
    root = hive_state.PROJECT = args.project.resolve()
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
