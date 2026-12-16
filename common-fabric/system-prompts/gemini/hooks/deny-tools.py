#!/usr/bin/env python3
"""Antigravity PreToolUse hook that denies tools disallowed by the global
instructions.

Denies ask_question, search_marketplace, and invoke_subagent calls that
request an isolated Workspace ("branch" or "share"), which would create
hidden worktrees outside the machine's ~/dev/commonfabric/REPO/XX layout.
"""

import json
import sys

DENIALS = {
    "ask_question": (
        "Do not use ask_question. Follow the global instructions: implement "
        "the rigorous option and report, or ask in plain text only when "
        "blocked on the user."
    ),
    "search_marketplace": "Do not search or suggest marketplace plugins.",
}

ISOLATED_WORKSPACES = ("branch", "share")


def decide(payload):
    call = payload.get("toolCall") if isinstance(payload, dict) else None
    if not isinstance(call, dict):
        return {"decision": "allow"}
    name = call.get("name") or ""
    if name in DENIALS:
        return {"decision": "deny", "reason": DENIALS[name]}
    if name == "invoke_subagent":
        args = call.get("args") or {}
        workspace = (args.get("Workspace") or "").strip().lower()
        if workspace in ISOLATED_WORKSPACES:
            return {
                "decision": "deny",
                "reason": (
                    "Do not use invoke_subagent with Workspace %r. Keep "
                    "Workspace set to 'inherit' and follow "
                    "review-subagent-isolation.md for isolated trees."
                    % workspace
                ),
            }
    return {"decision": "allow"}


def main():
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return
    json.dump(decide(payload), sys.stdout)


if __name__ == "__main__":
    main()
