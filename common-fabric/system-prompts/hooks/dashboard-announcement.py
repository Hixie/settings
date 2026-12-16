#!/usr/bin/env python3
"""Hook that tells the session when the dashboard announcement changes.

Supports both Claude Code (snake_case payloads on UserPromptSubmit,
PostToolUse, and SessionStart) and Antigravity (camelCase payloads on
PreInvocation).

Reads the current announcement from ~/.cache/dashboard-message.txt while
holding a shared flock(2) lock on it, so it never sees the file half
written, and compares it, with surrounding whitespace removed, to the
announcement this session last saw. A missing file counts as a blank
announcement, and so does a session that has seen nothing yet. The
last-seen value is kept in a file in the session's own directory next to
its transcript (or in artifactDirectoryPath/scratch for Antigravity), so it
is deleted along with the session. The hook holds a lock on that file while
it compares and records, so hooks for parallel tool calls report each
change once.

Each notice ends with a command that waits until the announcement differs
from the file's exact contents, then prints the new announcement and
exits.
"""

import fcntl
import json
import os
import shlex
import sys

MESSAGE = os.path.expanduser("~/.cache/dashboard-message.txt")
WAIT = os.path.expanduser(
    "~/dev/contraptions/event-stream-wait/event-stream-wait.py")
STREAM = "https://dashboard.saga-castor.ts.net/events"


def state_dir(payload, antigravity):
    if antigravity:
        artifact_dir = payload.get("artifactDirectoryPath")
        if artifact_dir:
            return os.path.join(artifact_dir, "scratch")
        return os.path.splitext(payload["transcriptPath"])[0]
    return os.path.splitext(payload["transcript_path"])[0]


def main():
    payload = json.load(sys.stdin)
    antigravity = "hookEventName" in payload
    if not antigravity and "agent_id" in payload:
        return
    try:
        with open(MESSAGE, encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_SH)
            exact = f.read()
    except FileNotFoundError:
        exact = ""
    current = exact.strip()
    session_dir = state_dir(payload, antigravity)
    os.makedirs(session_dir, exist_ok=True)
    fd = os.open(os.path.join(session_dir, "dashboard-announcement"),
                 os.O_RDWR | os.O_CREAT, 0o600)
    with open(fd, "r+", encoding="utf-8") as seen:
        fcntl.flock(seen, fcntl.LOCK_EX)
        last = seen.read()
        if last != current:
            seen.seek(0)
            seen.truncate()
            seen.write(current)
    event = payload["hookEventName"] if antigravity else payload["hook_event_name"]
    if not antigravity and event == "SessionStart":
        last = ""
    if last == current:
        return
    if current:
        context = "New dashboard announcement: " + current
    else:
        context = "(The dashboard announcement has been cleared.)"
    context += ("\nTo wait until it changes: "
                + shlex.join([WAIT, STREAM, "message.text", exact]))
    if antigravity:
        json.dump({
            "injectSteps": [
                {"systemMessage": {"systemMessage": context}},
            ],
        }, sys.stdout, ensure_ascii=False)
    else:
        json.dump({"hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": context,
        }}, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
