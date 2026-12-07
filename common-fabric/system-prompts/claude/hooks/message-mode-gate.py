#!/usr/bin/env python3
"""PreToolUse hook that stops a message to another session when the two
sessions are in different permission modes.

The desktop app holds a message from one session to another for the
user's approval when the sessions' permission modes differ, so the agent in
the other session never sees it, and the sender learns only that delivery
is "unconfirmed". Registered for mcp__ccd_session_mgmt__send_message and
SendMessage, the hook finds the sessions the call addresses among the
desktop app's records, which ~/bin/agent-sessions reads, and compares the
mode the app saved for each with the sender's mode from the hook payload.
When they differ, it denies the call and tells the agent which mode to
lower, and to what, before sending again.

Either tool can address a session that has not been archived by its ID
(the hook also accepts the ID without "local_"). send_message can also address it as "parent", or
by the short name of a session in the sender's family, the sessions
descended from the same first session; SendMessage, by its title as
ListAgents prints it, with or without the "[ref]" that follows. When an
address names several sessions, the hook denies the call and asks for an
ID. It makes no decision about an address that names no such session, such
as a subagent's name. When the hook cannot check, it denies the call with
the reason.
"""

import importlib.machinery
import importlib.util
import json
import os
import re
import sys

TOOL = os.path.join(os.path.expanduser("~"), "bin", "agent-sessions")

# The "[ref]" that ListAgents prints after a session's title.
REF = re.compile(r"\s+\[[0-9a-f]+\]$")


def load_tool():
    loader = importlib.machinery.SourceFileLoader("agent_sessions", TOOL)
    module = importlib.util.module_from_spec(
        importlib.util.spec_from_loader("agent_sessions", loader))
    loader.exec_module(module)
    return module


def deny(reason):
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}


def spawned(record):
    return record.get("spawnedFrom") or {}


def first(records, sid):
    """The first session of the chain of sessions that started `sid`."""
    chain = []
    while sid and sid not in chain:
        chain.append(sid)
        sid = spawned(records.get(sid, {})).get("sessionId")
    return chain[-1]


def advice(mode, other, sid, modes):
    """What to do when this session is in `mode` and session `sid` is in
    `other`: lower the higher of the two, never raise the lower."""
    lower = min(mode, other, key=modes.index)
    target = "self" if lower == other else sid
    return ("Lower %s mode first: call "
            "mcp__ccd_session_mgmt__set_session_permission_mode with session_id "
            "\"%s\" and mode \"%s\".%s Then send the message again, to %s. "
            "Never raise a session's mode." % (
                "your own" if target == "self" else "that session's", target, lower,
                "" if modes.index(lower) >= modes.index("auto") else
                " In %s mode the user has to approve much of what a session "
                "does; if that would stop work, tell the user instead of "
                "sending." % lower, sid))


def decide(payload, tool):
    """The hook's output for a payload, or None to make no decision."""
    mode, call = payload.get("permission_mode"), payload["tool_input"]
    by_title = payload["tool_name"] == "SendMessage"
    to = call.get("to" if by_title else "session_id")
    if mode not in tool.MODES or not isinstance(to, str):
        return None
    records = tool.desktop_records()
    sender = tool.process_records().get(
        payload["session_id"], {}).get("hostSessionId")
    full = "local_" + to.removeprefix("local_")

    def named(sid, record):
        if sid == full:
            return True
        if by_title:
            return record.get("title") in (to, REF.sub("", to))
        if to == "parent":
            return sid == spawned(records.get(sender, {})).get("sessionId")
        return bool(sender) and spawned(record).get("name") == to and (
            first(records, sid) == first(records, sender))

    targets = [(sid, record) for sid, record in records.items()
               if sid != sender and not record.get("isArchived")
               and named(sid, record)]
    held = [(sid, record["permissionMode"]) for sid, record in targets
            if record.get("permissionMode") in tool.MODES
            and record["permissionMode"] != mode]
    if not held:
        return None
    reason = ("This session is in %s mode. The desktop app holds a message "
              "between sessions in different permission modes for the user's "
              "approval, so the agent in the other session would never see "
              "it.\n\n" % mode)
    if len(targets) > 1:
        return deny(reason + "\"%s\" names %d sessions: %s. Address the one "
                    "you mean by its local_ ID." % (
                        to, len(targets), ", ".join(sid for sid, _ in targets)))
    (sid, other), = held
    return deny(reason + "\"%s\" (%s) is in %s mode. %s" % (
        targets[0][1].get("title"), sid, other,
        advice(mode, other, sid, tool.MODES)))


def main():
    try:
        decision = decide(json.load(sys.stdin), load_tool())
    except Exception as error:
        decision = deny("The hook that checks that two sessions are in the "
                        "same permission mode before a message between them "
                        "failed: %r\n\nReport this to the user." % error)
    if decision:
        json.dump(decision, sys.stdout)


if __name__ == "__main__":
    main()
