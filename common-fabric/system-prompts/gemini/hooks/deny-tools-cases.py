#!/usr/bin/env python3
"""Cases for deny-tools.py, the Antigravity PreToolUse tool gate."""

import json
import os
import subprocess
import sys

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "deny-tools.py")

CASES = [
    ("ask_question denied", "ask_question", {"questions": []}, "deny"),
    ("search_marketplace denied", "search_marketplace", {"queries": ["foo"]}, "deny"),
    ("invoke_subagent branch denied", "invoke_subagent", {"Workspace": "branch"}, "deny"),
    ("invoke_subagent share denied", "invoke_subagent", {"Workspace": "share"}, "deny"),
    ("invoke_subagent SHARE case-insensitive denied", "invoke_subagent", {"Workspace": "SHARE"}, "deny"),
    ("invoke_subagent inherit allowed", "invoke_subagent", {"Workspace": "inherit"}, "allow"),
    ("invoke_subagent default allowed", "invoke_subagent", {}, "allow"),
    ("unrelated tool allowed", "read_file", {"Path": "/tmp/x"}, "allow"),
]


def main():
    failures = 0
    for description, name, args, expected in CASES:
        payload = {
            "hookEventName": "PreToolUse",
            "toolCall": {"id": "t1", "name": name, "args": args},
        }
        run = subprocess.run(
            [sys.executable, HOOK],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
        )
        ok = run.returncode == 0
        decision = None
        if ok:
            try:
                body = json.loads(run.stdout)
                decision = body.get("decision")
                ok = decision == expected and (
                    expected != "deny" or bool(body.get("reason"))
                )
            except ValueError:
                ok = False
        failures += not ok
        print("%s %s: %s" % ("PASS" if ok else "FAIL", description, decision or run.stderr.strip()))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
