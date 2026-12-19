#!/usr/bin/env python3
"""Token-efficient E2E runner wrapper for RuneCash.

Runs a command for a named scenario, writes full stdout/stderr to
/tmp/runecash-e2e/<suite>/<scenario>.log, and prints a single structured line:
  PASS <scenario> <ms>ms
  FAIL <scenario> <ms>ms (exit=<rc>, log=<path>)
  SKIP <scenario> 0ms (<reason>)

On failure only, prints a concise tail excerpt from the log.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

LOG_ROOT = Path(os.environ.get("RUNECASH_E2E_LOG_DIR", "/tmp/runecash-e2e"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Compact E2E scenario runner")
    parser.add_argument("--suite", required=True, help="Suite name (e.g. mobile, server, sync, contracts)")
    parser.add_argument("--scenario", required=True, help="Scenario identifier")
    parser.add_argument("--skip", default=None, help="Skip scenario with reason and exit 0")
    parser.add_argument("--tail-lines", type=int, default=20, help="Excerpt lines on failure")
    parser.add_argument("cmd", nargs=argparse.REMAINDER, help="Command to execute after --")
    args = parser.parse_args()

    if args.skip is not None:
        print(f"SKIP {args.suite}/{args.scenario} 0ms ({args.skip})")
        return 0

    cmd = list(args.cmd)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        print(f"FAIL {args.suite}/{args.scenario} 0ms (no command provided)", file=sys.stderr)
        return 2

    suite_dir = LOG_ROOT / args.suite
    suite_dir.mkdir(parents=True, exist_ok=True)
    safe_name = args.scenario.replace("/", "_").replace(" ", "_")
    log_path = suite_dir / f"{safe_name}.log"

    t0 = time.monotonic()
    with log_path.open("wb") as log_file:
        proc = subprocess.run(cmd, stdout=log_file, stderr=subprocess.STDOUT)
    elapsed_ms = int((time.monotonic() - t0) * 1000)

    if proc.returncode == 0:
        print(f"PASS {args.suite}/{args.scenario} {elapsed_ms}ms")
        return 0

    print(f"FAIL {args.suite}/{args.scenario} {elapsed_ms}ms (exit={proc.returncode}, log={log_path})")
    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    excerpt = lines[-args.tail_lines :] if len(lines) > args.tail_lines else lines
    for line in excerpt:
        print(f"  | {line}")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
