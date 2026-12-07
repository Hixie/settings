#!/usr/bin/env python3
"""Cases for message-mode-gate.py, the PreToolUse hook that stops a message
to another session when the two sessions are in different permission modes.

Run it with no arguments. It builds a made-up home directory holding the
desktop app's records of a few sessions, and links to this repository's
agent-sessions (or, outside it, the installed one) and spawn gate, which
the hook loads from there. It runs the hook on each payload below with
HOME set to that directory, and reads the decision it writes on standard
output. It reports one line per case. The exit status is 0 when every case
decided the way it should and 1 otherwise. agent-sessions's own cases run
these too, so that a change to agent-sessions that breaks the hook fails
there.
"""

import json
import os
import subprocess
import sys
import tempfile

HOOKS = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HOOKS, "message-mode-gate.py")
GATE = os.path.join(HOOKS, "spawn-task-gate.py")
# agent-sessions in the same checkout, or, for the installed copy of these
# cases, the installed agent-sessions, which the installed hook uses.
TOOL = next(path for path in (
    os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HOOKS))),
                 "shell", "bin", "agent-sessions"),
    os.path.join(os.path.expanduser("~"), "bin", "agent-sessions"))
    if os.path.exists(path))
ACCOUNT = "a23bb978-92b8-47e3-9506-13ebf22aa322"
ORG = "1fa7757f-90cc-4983-affb-240281cd95d2"


def uuid(n):
    return "%08x-0000-4000-8000-%012x" % (n, n)


def sid(n):
    return "local_" + uuid(n)


def cli(n):
    return uuid(1000 + n)


def home(directory, sessions, tool=True):
    """A home directory holding the desktop app's record of each session in
    `sessions`, a list of (number, title, fields), and, if `tool`, links to
    the hook's helpers, and a Codex database that cannot be read, which the
    hook has no need to read."""
    os.makedirs(os.path.join(directory, ".claude", "hooks"))
    os.symlink(GATE, os.path.join(directory, ".claude", "hooks",
                                  "spawn-task-gate.py"))
    os.makedirs(os.path.join(directory, "bin"))
    if tool:
        os.symlink(TOOL, os.path.join(directory, "bin", "agent-sessions"))
    os.makedirs(os.path.join(directory, ".codex"))
    with open(os.path.join(directory, ".codex", "state_1.sqlite"), "w",
              encoding="utf-8") as handle:
        handle.write("not a database")
    folder = os.path.join(directory, "Library", "Application Support", "Claude",
                          "claude-code-sessions", ACCOUNT, ORG)
    os.makedirs(folder)
    processes = os.path.join(directory, ".claude", "sessions")
    os.makedirs(processes)
    for n, title, fields in sessions:
        with open(os.path.join(folder, sid(n) + ".json"), "w",
                  encoding="utf-8") as handle:
            json.dump({"sessionId": sid(n), "cliSessionId": cli(n),
                       "title": title, "cwd": directory, "isArchived": False,
                       "lastActivityAt": 1000 + n, **fields}, handle)
        with open(os.path.join(processes, "%d.json" % n), "w",
                  encoding="utf-8") as handle:
            json.dump({"pid": n, "sessionId": cli(n),
                       "hostSessionId": sid(n)}, handle)
    return directory


SENDER = 1
PARENT = 2
SESSIONS = [
    (SENDER, "🧱 Sender", {"permissionMode": "auto", "spawnedFrom": {
        "sessionId": sid(PARENT), "name": "sender-name"}}),
    (PARENT, "✈️ Parent", {"permissionMode": "bypassPermissions"}),
    (3, "INFRAF0: ✋ Bypassing target", {"permissionMode": "bypassPermissions"}),
    (4, "🧱 Matching target", {"permissionMode": "auto", "spawnedFrom": {
        "sessionId": sid(PARENT), "name": "matching-sibling"}}),
    (5, "🧱 Bypassing sibling", {"permissionMode": "bypassPermissions",
                                "spawnedFrom": {"sessionId": sid(PARENT),
                                                "name": "bypassing-sibling"}}),
    (6, "💭 Planning target", {"permissionMode": "plan"}),
    (7, "🫖 Archived target", {"permissionMode": "bypassPermissions",
                              "isArchived": True}),
    (8, "🧱 Shared title", {"permissionMode": "auto"}),
    (9, "🧱 Shared title", {"permissionMode": "default"}),
    (10, "🧱 Unsaved mode", {}),
    (11, "🧱 Unrelated researcher", {"permissionMode": "bypassPermissions",
                                    "spawnedFrom": {"sessionId": sid(12),
                                                    "name": "researcher"}}),
    (13, "🧱 Child of an archived session", {
        "permissionMode": "auto", "spawnedFrom": {"sessionId": sid(7)}}),
    (14, "🧱 Sibling's child", {"permissionMode": "bypassPermissions",
                               "spawnedFrom": {"sessionId": sid(5),
                                               "name": "nephew"}}),
    (16, "🧱 Fix cache [beef]", {"permissionMode": "bypassPermissions"}),
    (15, "🧱 Restarted sender", {"permissionMode": "auto",
                                "cliSessionId": uuid(2015),
                                "spawnedFrom": {"sessionId": sid(PARENT)}}),
]

LOWER_TARGET = 'session_id "%s" and mode "auto"'


def call(to, mode="auto", tool="mcp__ccd_session_mgmt__send_message",
         sender=SENDER):
    field = "to" if tool == "SendMessage" else "session_id"
    return json.dumps({
        "hook_event_name": "PreToolUse", "session_id": cli(sender),
        "tool_name": tool, "tool_input": {field: to, "message": "hello"},
        "permission_mode": mode,
    })


def send(to, mode="auto"):
    return call(to, mode, "SendMessage")


# (description, standard input, None when the hook is to make no decision
# or else text its reason for denying the call is to contain)
CASES = [
    ("higher target by ID", call(sid(3)), LOWER_TARGET % sid(3)),
    ("higher target by ID without local_", call(uuid(3)),
     LOWER_TARGET % sid(3)),
    ("higher target by title and ref", send("INFRAF0: ✋ Bypassing target "
                                            "[52d66d]"),
     LOWER_TARGET % sid(3)),
    ("higher target by title", send("INFRAF0: ✋ Bypassing target"),
     LOWER_TARGET % sid(3)),
    ("higher sibling by short name", call("bypassing-sibling"),
     LOWER_TARGET % sid(5)),
    ("higher parent", call("parent"), LOWER_TARGET % sid(PARENT)),
    ("lower target", call(sid(6)), 'session_id "self" and mode "plan". '
     'In plan mode the user has to approve'),
    ("descendant of the same first session by short name", call("nephew"),
     LOWER_TARGET % sid(14)),
    ("parent of a sender whose record names an older Claude Code session",
     call("parent", sender=15), LOWER_TARGET % sid(PARENT)),
    ("title that ends in a bracketed word", send("🧱 Fix cache [beef]"),
     LOWER_TARGET % sid(16)),
    ("higher target from a sender below auto", call(sid(4), "default"),
     'session_id "%s" and mode "default". In default mode the user has to '
     'approve' % sid(4)),
    ("lower target by SendMessage", send(sid(6)),
     'session_id "self" and mode "plan"'),
    ("title shared by sessions in two modes", send("🧱 Shared title"),
     '"🧱 Shared title" names 2 sessions: %s, %s.' % (sid(8), sid(9))),
    ("target in the same mode by ID", call(sid(4)), None),
    ("target in the same mode by short name", call("matching-sibling"), None),
    ("target in the same mode by title", send("🧱 Matching target [0a1b2c]"),
     None),
    ("sender in the same higher mode", call(sid(3), "bypassPermissions"), None),
    ("parent in the same mode", call("parent", "bypassPermissions"), None),
    ("archived target", call(sid(7)), None),
    ("archived parent", call("parent", sender=13), None),
    ("short name in another family", call("researcher"), None),
    ("short name by SendMessage", send("bypassing-sibling"), None),
    ("parent by SendMessage", send("parent"), None),
    ("title by send_message", call("INFRAF0: ✋ Bypassing target"), None),
    ("target with no saved mode", call(sid(10)), None),
    ("subagent", send("helper"), None),
    ("main conversation", send("main"), None),
    ("start of an ID", call(sid(3)[:14]), None),
    ("parent of a sender with none", call("parent", sender=3), None),
    ("sender's own short name", call("sender-name"), None),
    ("no permission mode", json.dumps({
        "tool_name": "SendMessage", "tool_input": {"to": sid(3)}}), None),
    ("address that is not a string", json.dumps({
        "tool_name": "SendMessage", "tool_input": {"to": [sid(3)]},
        "permission_mode": "auto"}), None),
    ("payload that is not JSON", "not json", "hook that checks"),
]


def decision(directory, text):
    finished = subprocess.run(
        [sys.executable, HOOK], input=text, capture_output=True, text=True,
        env={**os.environ, "HOME": directory})
    out = finished.stdout.strip()
    output = (json.loads(out) if out else {}).get("hookSpecificOutput", {})
    return finished.returncode, output.get("permissionDecision"), \
        output.get("permissionDecisionReason") or ""


def check(description, directory, text, expected):
    code, verdict, reason = decision(directory, text)
    passed = code == 0 and (verdict is None if expected is None
                            else verdict == "deny" and expected in reason)
    print("%s  %s: %s" % ("ok  " if passed else "FAIL", description,
                          verdict or "no decision"))
    if not passed:
        print("      " + reason.replace("\n", "\n      "))
    return passed


def main():
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        directory = home(os.path.join(tmp, "home"), SESSIONS)
        for description, text, expected in CASES:
            failures += not check(description, directory, text, expected)
        broken = home(os.path.join(tmp, "broken"), SESSIONS, tool=False)
        failures += not check("agent-sessions missing", broken,
                              send("helper"), "hook that checks")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
