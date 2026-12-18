#!/usr/bin/env python3
"""Cases for agent-sessions, which answers questions about the Claude and
Codex sessions on this machine from the files those programs keep on disk.

Run it with no arguments. It builds a made-up home directory with sessions,
transcripts, worktrees and a Codex database, runs agent-sessions against it,
and reports one line per case. The exit status is 0 when every case passed
and 1 otherwise.

The home directory holds the spawn gate from this repository, so these cases
also check that agent-sessions and the gate agree. Sessions that the gate
counts as running have real processes: cat, run through a link whose name
contains "claude", reading from a pipe that closes when the cases end, so
they end with the cases however the cases end.
"""

import argparse
import atexit
import compression.zstd
import contextlib
import datetime
import glob
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

TESTS = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(os.path.dirname(TESTS), "bin", "agent-sessions")
REAL_GATE = os.path.join(os.path.dirname(os.path.dirname(TESTS)), "system-prompts", "claude",
                         "hooks", "spawn-task-gate.py")
MESSAGE_GATE_CASES = os.path.join(os.path.dirname(REAL_GATE), "message-mode-gate-cases.py")
HOME = tempfile.mkdtemp(prefix="agent-sessions-test-")
ACCOUNT, ORG = "a23bb978-92b8-47e3-9506-13ebf22aa322", "1fa7757f-90cc-4983-affb-240281cd95d2"
OTHER_ACCOUNT = "b23bb978-92b8-47e3-9506-13ebf22aa322"
SUPPORT = os.path.join(HOME, "Library", "Application Support", "Claude", "claude-code-sessions")
LABS = os.path.join(HOME, "dev", "commonfabric", "labs")
NOW = datetime.datetime.now(datetime.timezone.utc)
NOW_MS = int(NOW.timestamp() * 1000)
HOUR_MS = 3600 * 1000
PROCESSES = []


@atexit.register
def clean_up():
    """End the fixture processes and remove the made-up home directory,
    however the cases end."""
    for child in PROCESSES:
        child.stdin.close()
        child.wait()
    shutil.rmtree(HOME)


def write(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False)


def uuid(n):
    return "%08x-0000-4000-8000-%012x" % (n, n)


def stamp(minutes_ago):
    moment = NOW - datetime.timedelta(minutes=minutes_ago)
    return moment.isoformat().replace("+00:00", "Z")


def user(content, minutes_ago=5, **extra):
    return {"type": "user", "timestamp": stamp(minutes_ago),
            "message": {"role": "user", "content": content}, **extra}


def assistant(text, stop="end_turn", minutes_ago=4, **extra):
    return {"type": "assistant", "timestamp": stamp(minutes_ago),
            "message": {"role": "assistant", "stop_reason": stop,
                        "content": [{"type": "text", "text": text}]}, **extra}


def queue(operation, minutes_ago=3, content=None):
    return {"type": "queue-operation", "operation": operation, "timestamp": stamp(minutes_ago),
            "content": content}


def subagent(agent, minutes_ago):
    return launched(agent, minutes_ago, "agentId")


def absorbed(message, minutes_ago):
    """A message delivered in the middle of a turn."""
    return {"type": "attachment", "timestamp": stamp(minutes_ago), "attachment": {
        "type": "queued_command", "prompt": message["message"]["content"]}}


def launched(task, minutes_ago, field="backgroundTaskId"):
    """A tool result saying a background task, subagent or monitor started."""
    return user([{"type": "tool_result", "tool_use_id": "t", "content": "started %s" % task}],
                minutes_ago, toolUseResult={field: task, **(
                    {"status": "async_launched"} if field == "agentId" else {})})


def notice(task, minutes_ago=2, status="completed"):
    return user("<task-notification>\n<task-id>%s</task-id>\n<status>%s</status>\n"
                "</task-notification>" % (task, status), minutes_ago)


def message_of(record):
    return record["message"]["content"]


def hand_back(agent, minutes_ago=2):
    return user('Another Claude session sent a message:\n<agent-message from="%s">\nreport\n'
                "</agent-message>" % agent, minutes_ago, isMeta=True)


def monitor_event(task, minutes_ago=2):
    return user("<task-notification>\n<task-id>%s</task-id>\n<summary>Monitor event: "
                "line</summary>\n</task-notification>" % task, minutes_ago)


FINISHED = [user("do it"), assistant("done")]


def delegation(source, text):
    """A message from another Codex thread, as Codex delivers it."""
    return ("<codex_delegation>\n  <source_thread_id>%s</source_thread_id>\n  "
            "<input>%s</input>\n</codex_delegation>" % (source, text))


DELEGATION = delegation(uuid(77), "yes, in the north")
# A Codex thread that sends a message to another thread and receives one,
# which Codex records both as an event and as a response item. A subagent's
# thread starts with copies of its parent's response items, so a response
# item alone is not a message to the thread.
CODEX_TALKS = {"said": "count the okapis", "replied": "the okapis are counted", "extra": [
    ("response_item", {"type": "function_call_output", "name": "send_message_to_thread",
                       "output": delegation(uuid(79), "copied from the parent")}),
    ("event_msg", {"type": "item_completed", "item": {
        "type": "McpToolCall", "server": "codex_app", "tool": "send_message_to_thread",
        "arguments": {"threadId": uuid(78), "prompt": "are you counting okapis?"}}}),
    ("event_msg", {"type": "item_completed", "item": {
        "type": "McpToolCall", "server": "codex_app", "tool": "send_message_to_thread",
        "status": "failed", "arguments": {"threadId": uuid(78), "prompt": "never arrived"}}}),
    ("event_msg", {"type": "item_completed", "item": {
        "type": "McpToolCall", "server": "codex_app", "tool": "set_thread_title",
        "arguments": {"title": "🧱 okapis"}}}),
    ("response_item", {"type": "function_call_output", "name": "send_message_to_thread",
                       "namespace": "codex_app", "output": DELEGATION}),
    ("event_msg", {"type": "item_completed", "item": {
        "type": "FunctionCallOutput", "name": "send_message_to_thread", "output": DELEGATION}})]}
KILLED_NOTICE = ("<task-notification>\n<task-id>bw1</task-id>\n<status>killed</status>\n"
                 "</task-notification>")


def transcript(cli, records):
    path = os.path.join(HOME, ".claude", "projects", "-x", cli + ".jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.writelines(json.dumps(record) + "\n" for record in records)
    return path


def desktop(n, title, folder=ORG, account=ACCOUNT, records=None, **fields):
    sid = "local_" + uuid(n)
    write(os.path.join(SUPPORT, account, folder, sid + ".json"), {
        "sessionId": sid, "cliSessionId": uuid(1000 + n), "title": title,
        "cwd": os.path.join(HOME, "dev", "commonfabric"), "isArchived": False,
        "permissionMode": "auto", "model": "claude-opus-5-5",
        "createdAt": NOW_MS - 48 * HOUR_MS, "lastActivityAt": NOW_MS - HOUR_MS, **fields})
    if records is not None:
        transcript(uuid(1000 + n), records)
    return sid


def card(task, title, **fields):
    """A card that proposes a session, as the app records it."""
    return {"id": task, "title": title, "prompt": "Task:\nUse it.",
            "expiresAt": NOW_MS + HOUR_MS, **fields}


def process(n, sid, title, cwd, status="idle"):
    """A running process for a session, and Claude Code's file for it."""
    child = subprocess.Popen([os.path.join(HOME, "bin", "claude-fixture")],
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
    PROCESSES.append(child)
    write(os.path.join(HOME, ".claude", "sessions", "%d.json" % child.pid), {
        "pid": child.pid, "sessionId": uuid(1000 + n), "hostSessionId": sid,
        "cwd": cwd, "name": title, "status": status, "startedAt": NOW_MS - 30 * 60 * 1000,
        "updatedAt": NOW_MS - 20 * 60 * 1000})


def running(n, title, cwd=None, status="idle", records=FINISHED, **fields):
    """A desktop session with a running process, by default with a
    finished turn."""
    cwd = cwd or os.path.join(HOME, "dev", "commonfabric")
    sid = desktop(n, title, cwd=cwd, records=records, **fields)
    process(n, sid, title, cwd, status)
    return sid


def tool_calls(text, minutes_ago, *calls, **extra):
    """An agent's message that also calls tools, given as (name, input)."""
    record = assistant(text, minutes_ago=minutes_ago, **extra)
    record["message"]["content"] += [{"type": "tool_use", "id": "%s-%d" % (extra.get("uuid"), index),
                                      "name": name, "input": arguments}
                                     for index, (name, arguments) in enumerate(calls)]
    return record


def cross_session(sender, text):
    """A message from another Claude session, as Claude Code delivers it."""
    return ('Another Claude session sent a message:\n<cross-session-message from="%s" '
            'from-name="a title">\n%s\n</cross-session-message>' % (sender, text))


def rollout(tid, ending, hours_ago, said=None, replied=None, extra=()):
    """A Codex thread's transcript, whose last turn ends with `ending`
    `hours_ago`, and in which the user said `said`, then `extra` records
    happened, given as (type, payload), and then the agent replied
    `replied`."""
    path = os.path.join(HOME, ".codex", "sessions", tid + ".jsonl")
    events = [("event_msg", event) for event in (
        {"type": "task_started"}, {"type": "item_completed", "item": {
            "type": "UserMessage", "content": [{"type": "text", "text": said or "go"}]}})]
    events += [*extra, ("event_msg", {"type": "item_completed", "item": {
        "type": "AgentMessage", "content": [{"type": "Text", "text": replied or "done"}]}}),
        ("event_msg", {"type": ending})]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.writelines(json.dumps({"timestamp": stamp(hours_ago * 60 + len(events) - 1 - index),
                                      "type": kind, "payload": event}) + "\n"
                          for index, (kind, event) in enumerate(events))
    return path


def git(*arguments):
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
                    "-c", "commit.gpgsign=false", *arguments], check=True, capture_output=True)


def repository(parent, remote, worktrees):
    """A repository in parent/root whose `remote` main branch, if any, is its
    first commit, with a worktree on that commit for each code given."""
    root = os.path.join(parent, "root")
    git("init", "-q", "-b", "main", root)
    git("-C", root, "commit", "-q", "--allow-empty", "-m", "first")
    if remote:
        git("-C", root, "update-ref", "refs/remotes/%s/main" % remote, "HEAD")
    for code in worktrees:
        git("-C", root, "worktree", "add", "-q", "-b", code.lower(), os.path.join(parent, code))


def build():
    """Worktrees: labs EF, 1A, 2B, EN and EQ on upstream's main, EA and EH one
    commit past it, EK with uncommitted changes, f0, which git lists in
    lower case but whose directory is gone, and VA to VH and EZ, which are
    not repositories;
    cfs EM on origin's main and EJ; infra EP on a repository with no remote,
    and E0; fbrc.social E0 and E1 on origin's main; the main worktrees of those
    repositories and of weaver; contraptions; the dogfood and fishfood
    directories; and land, which has no main worktree. Not on disk: cfs FG and
    EG, and Deno's main worktree."""
    commonfabric = os.path.join(HOME, "dev", "commonfabric")
    repository(LABS, "upstream", ["EF", "1A", "2B", "EA", "EH", "EK", "EN", "EQ"])
    for code in ("EA", "EH"):
        git("-C", os.path.join(LABS, code), "commit", "-q", "--allow-empty", "-m", "unlanded")
    # An origin whose main branch has EH's commit, which upstream's does not.
    git("-C", os.path.join(LABS, "root"), "update-ref", "refs/remotes/origin/main", "eh")
    write(os.path.join(LABS, "EK", "scratch.txt"), "uncommitted")
    git("-C", os.path.join(LABS, "root"), "worktree", "add", "-q", "-b", "f0",
        os.path.join(LABS, "f0"))
    shutil.rmtree(os.path.join(LABS, "f0"))
    repository(os.path.join(commonfabric, "cfs"), "origin", ["EM"])
    repository(os.path.join(commonfabric, "infra"), None, ["EP"])
    repository(os.path.join(commonfabric, "fbrc.social"), "origin", ["E0", "E1"])
    for path in ("labs/VA", "labs/VB", "labs/V5", "labs/VC", "labs/VD", "labs/VE/src",
                 "labs/VF", "labs/VG", "labs/VH", "labs/EZ",
                 "cfs/EJ", "infra/E0", "weaver/root", "land", "../contraptions", "dogfood/cfs",
                 "fishfood/weaver/apple"):
        os.makedirs(os.path.join(commonfabric, path))
    hooks = os.path.join(HOME, ".claude", "hooks")
    os.makedirs(hooks)
    os.symlink(REAL_GATE, os.path.join(hooks, "spawn-task-gate.py"))
    os.makedirs(os.path.join(HOME, "bin"))
    os.symlink("/bin/cat", os.path.join(HOME, "bin", "claude-fixture"))
    os.symlink("/bin/cat", os.path.join(HOME, "bin", "codex"))
    PROCESSES.append(subprocess.Popen([os.path.join(HOME, "bin", "codex")],
                                      stdin=subprocess.PIPE, stdout=subprocess.DEVNULL))

    idle = NOW_MS - 13 * HOUR_MS
    ids = {
        "vb": running(1, "VB: 🟠 #10235 Highlight Jinja templates"),
        "va": running(2, "VA: 📚 (VB) Terraform templates in cf view",
                      spawnedFrom={"sessionId": "local_parent", "taskId": "task_1"}),
        "stacked-dangling": running(3, "ℂEJ: 📚 (ℂFG, ℂEG) Split the scheduler"),
        "infra-1": running(4, "INFRAE0: 🧱 Move the runners"),
        "infra-2": running(5, "INFRAE0, V5: 🐤 Rotate keys"),
        "dormant": desktop(6, "VA, V5: ⏸️ Paused work", permissionMode="bypassPermissions",
                           lastActivityAt=idle, records=FINISHED),
        "unguarded": desktop(7, "contraptions: ✅ Finished tool", lastActivityAt=idle,
                             postTurnSummary={"status_detail": "merged the gizmo"},
                             records=FINISHED),
        "archived": desktop(8, "ℂFG, 𝛌Q1: 📚 Old scheduler work", isArchived=True),
        "strange": running(9, "𝛌G3, #12: 🧱 Unknown prefix"),
        "merged": running(10, "VC: 🪻 #77 Landed work"),
        "waiting": running(11, "VD: 📚 (VC) Waits on landed work"),
        "digit": running(12, "1A: 🧱 Holds a digit worktree"),
        "by-directory": running(13, "🧱 Works by directory",
                                cwd=os.path.join(LABS, "VE", "src")),
        "limit": desktop(14, "🧱 Hit the limit", records=[
            user("go"), assistant("You've hit your limit", isApiErrorMessage=True)]),
        "no-transcript": desktop(15, "🧱 Never started"),
        "busy": running(16, "🧱 Busy now", status="busy",
                        records=[user("go"), assistant("running", stop="tool_use")]),
        "unlisted": running(17, "📚 Android photos"),
        "dotted": running(41, "fbrc.social-E0: 🧱 Move jobs"),
        "fishfood": running(42, "fishfood: 🐤 Update fishfood"),
        "in-fishfood": running(43, "🧱 Works in a fishfood clone", cwd=os.path.join(
            commonfabric, "fishfood", "weaver", "apple")),
        "dogfood": running(44, "dogfood: 🧱 Update dogfood"),
        "reads-cfs-1": running(45, "cfs: 💬 Review the routes"),
        "reads-cfs-2": running(46, "CFS, labs: 💬 Review the routes again"),
        "in-labs-root": running(47, "💬 Reads by directory", cwd=os.path.join(LABS, "root")),
        "reads-dormant": desktop(48, "Infra: 💬 Reads the rules", records=FINISHED),
        "reads-missing": running(49, "deno: 💬 Reads Deno"),
        "stacked-main": running(50, "📚 (cfs, fbrc.social) Waits on repositories"),
        "no-repository": running(51, "land: 💬 Names no repository"),
        "proposes": running(52, "🐤 Proposes work", backgroundTaskSuggestions=[
            card("task_held", "VG: 🐞 Take a held worktree"),
            card("task_free", "EN, INFRAEN: 🐞 Take free worktrees"),
            card("task_twice", "ℂEN: 🐞 Take a worktree"),
            card("task_own_1", "EO: 🐞 Propose it"),
            card("task_own_2", "EO: 🐝 Propose it again"),
            card("task_main", "fbrc.social: 🐞 Read the jobs"),
            card("task_none", "🐞 Think"),
            card("task_expired", "EF: 🐞 Too late", expiresAt=NOW_MS - HOUR_MS)]),
        "proposes-dormant": desktop(53, "🐤 Proposes the same work", records=FINISHED,
                                    backgroundTaskSuggestions=[
                                        card("task_again", "ℂEN: 🐞 Take it too")]),
        "proposed-archived": desktop(54, "🪻 Proposed work once", isArchived=True,
                                     backgroundTaskSuggestions=[
                                         card("task_archived", "2B: 🐞 Never started")]),
        "moved": desktop(18, "🧱 Moved away", cwd=os.path.join(HOME, "dev", "gone"),
                         lastActivityAt=idle, records=FINISHED),
        "long-tail": desktop(21, "🧱 Long tail", records=FINISHED + [
            user("a subagent's message", 1, isSidechain=True),
            {"type": "custom-title", "timestamp": stamp(1), "padding": "x" * 100000}]),
        "archived-moved": desktop(22, "🧱 Archived and moved", isArchived=True,
                                  cwd=os.path.join(HOME, "dev", "gone")),
        "gone-worktree": running(23, "VZ: 🧱 Gone worktree"),
        "restarted": desktop(24, "🧱 Restarted", cliSessionId=uuid(2024),
                             priorCliSessionIds=[uuid(3024), uuid(4024)]),
        "record-lags": running(56, "🧱 Record lags", cliSessionId=uuid(2056)),
        "stacked-two": running(25, "VH: 📚 (EQ, V5) Waits on EQ"),
        "empty": desktop(27, "🧱 Empty transcript", records=[
            {"type": "custom-title", "timestamp": stamp(1), "customTitle": "x"}]),
        "replayed-then-shell": desktop(28, "🧱 Replayed notice, then a shell command", records=[
            user("go", 40), hand_back("a9", 30), assistant("seen", minutes_ago=29),
            {"type": "custom-title", "timestamp": stamp(20), "padding": "x" * 100000},
            user("more", 10), assistant("done", minutes_ago=9), notice("a9", 2),
            user("<bash-input>ls</bash-input>", 1)]),
        "replayed-twice": desktop(29, "🧱 Two replayed notices", records=[
            user("go", 40), hand_back("a9", 30), assistant("seen", minutes_ago=29),
            {"type": "custom-title", "timestamp": stamp(20), "padding": "x" * 100000},
            user("more", 10), hand_back("a8", 9), assistant("done", minutes_ago=8),
            notice("a9", 2), notice("a8", 1)]),
        "old-launch": desktop(36, "🧱 Launched long before the end", records=[
            user("go", 50), launched("b8", 49), assistant("running", minutes_ago=48),
            {"type": "custom-title", "timestamp": stamp(20), "padding": "x" * 100000},
            user("more", 10), assistant("still running", minutes_ago=9)]),
        "old-subagent": desktop(39, "🧱 Subagent started long before the end", records=[
            user("go", 50), subagent("a8", 49), assistant("running", minutes_ago=48),
            {"type": "custom-title", "timestamp": stamp(20), "padding": "x" * 100000},
            user("more", 10), assistant("still running", minutes_ago=9)]),
        "old-launch-ended": desktop(37, "🧱 Launched and ended long before the end", records=[
            user("go", 50), launched("b7", 49), notice("b7", 40),
            assistant("it ended", minutes_ago=39),
            {"type": "custom-title", "timestamp": stamp(20), "padding": "x" * 100000},
            user("more", 10), assistant("done", minutes_ago=9)]),
        "early-ends": desktop(38, "🧱 Tasks that ended long before the end", records=[
            user("go", 60), subagent("a6", 59),
            launched("m6", 58, "taskId"),
            launched("b6", 57), hand_back("a6", 50),
            user("<task-notification>\n<task-id>m6</task-id>\n<event>[Monitor expired after "
                 "5m with no events delivered.]</event>\n</task-notification>", 49),
            {**assistant("stopping"), "message": {"role": "assistant", "stop_reason": "end_turn",
                                                  "content": [{"type": "tool_use", "id": "s",
                                                               "name": "TaskStop",
                                                               "input": {"task_id": "b6"}}]}},
            {"type": "custom-title", "timestamp": stamp(20), "padding": "x" * 100000},
            user("more", 10), assistant("done", minutes_ago=9), notice("a6", 1)]),
        "queued-replay": desktop(35, "🧱 Queued replay", records=[
            user("go", 40), hand_back("a7", 30), assistant("seen", minutes_ago=29),
            {"type": "custom-title", "timestamp": stamp(20), "padding": "x" * 100000},
            user("more", 10), assistant("done", minutes_ago=9),
            queue("enqueue", 1, notice("a7")["message"]["content"])]),
        "stopped-long-ago": desktop(30, "🧱 Stopped long ago", lastActivityAt=idle, records=[
            user("go"), user("[Request interrupted by user]")]),
        "unanswered": desktop(31, "🧱 Unanswered notice", records=FINISHED + [notice("zz")]),
        "absorbed": desktop(32, "🧱 Absorbed report", records=[
            user("go", 70), subagent("a5", 60), absorbed(hand_back("a5"), 30),
            absorbed(notice("a5"), 30), assistant("done", minutes_ago=29)]),
        "merged-killed": desktop(33, "🪻 Merged, and its watcher was killed",
                                 records=FINISHED + [queue("enqueue", 1, KILLED_NOTICE)]),
        "watching-killed": desktop(34, "🦚 Watching, and its watcher was killed",
                                   records=FINISHED + [queue("enqueue", 1, KILLED_NOTICE)]),
        "zebra": desktop(40, "🧱 Zebra hunt", records=[
            user("find the zebra please", 30),
            user([{"type": "tool_result", "tool_use_id": "t", "content": "zebra.txt"}], 29),
            user("a zebra a subagent saw", 28, isSidechain=True),
            assistant("found the Zebra in the stable", minutes_ago=27),
            user('the keeper said "stripes"\tthen\nleft', 26), assistant("noted", minutes_ago=25),
            user("Stop hook feedback: zebra", 24, isMeta=True),
            user("<task-notification>\n<summary>zebra done</summary>\n</task-notification>", 23),
            user("<system-reminder>a zebra</system-reminder>", 22),
            user("Summary of the conversation: a zebra", 21, isCompactSummary=True),
            assistant("ok", minutes_ago=20)]),
        "replayed": desktop(26, "🧱 Replayed notice", records=[
            user("go", 40), hand_back("a9", 30), assistant("seen", minutes_ago=29),
            {"type": "custom-title", "timestamp": stamp(20), "padding": "x" * 100000},
            user("more", 10), assistant("done", minutes_ago=9), notice("a9", 1)]),
    }
    # Two sessions started in a terminal, which the desktop app does not know.
    for n, title in ((19, "VF: 🧱 Terminal one"), (20, "VG: 🧱 Terminal two")):
        process(n, None, title, os.path.join(HOME, "dev", "commonfabric"))
        transcript(uuid(1000 + n), FINISHED)
    ids["terminal-1"], ids["terminal-2"] = uuid(1019), uuid(1020)
    transcript(uuid(3024), [user("go"), assistant("running", stop="tool_use")])
    transcript(uuid(4024), FINISHED)
    # A session that talks to other sessions and restarted once. Its newer
    # transcript repeats all but the first of the older one's records.
    ids["talker"] = desktop(55, "🧱 Talks to sessions", cliSessionId=uuid(2055),
                            priorCliSessionIds=[uuid(3055)])
    peer = ids["vb"]
    older = [
        user("first, a word about giraffes", 61, uuid="g0"),
        user("<system-reminder>a reminder about giraffes</system-reminder>\n"
             "please map the giraffes", 60, uuid="g1"),
        tool_calls("mapping the giraffes", 59,
                   ("SendMessage", {"to": peer, "message": "are you mapping giraffes too?"}),
                   ("SendMessage", {"to": "a1b2c3d4e5f6a7b8c", "message": "subagent, go on"}),
                   uuid="g2"),
        user(cross_session(peer, "no, only okapis"), 58, isMeta=True, uuid="g3"),
        {**hand_back("a1b2c3d4e5f6a7b8c", 57), "uuid": "g4"}]
    newer = [
        # A program's message, and messages from sessions named by socket,
        # with and without the session's ID.
        {**absorbed(user('<cross-session-message from-name="send-pr" from-mode="prompting">\n'
                         "review the giraffe PR\n</cross-session-message>"), 45), "uuid": "g12"},
        user("<system-reminder>a reminder</system-reminder>\nAnother Claude session sent a "
             'message:\n<cross-session-message from="uds:/tmp/cc-socks/76449.sock" '
             'from-session="%s" from-name="a title" from-mode="prompting">\nthe fence is down\n'
             "</cross-session-message>" % ids["va"], 44, isMeta=True, uuid="g13"),
        user(cross_session("uds:/tmp/cc-socks/5.sock", "who holds VB?"), 43, isMeta=True,
             uuid="g14"),
        tool_calls("asking around", 42,
                   ("SendMessage", {"to": "uds:/tmp/cc-socks/2.sock", "message": "fence status?"}),
                   ("SendMessage", {"to": "VG: 🧱 Terminal two", "message": "count with me"}),
                   ("mcp__ccd_session__start_session", {"proposal_id": "task_1cee9098"}),
                   uuid="g15"),
        # Two messages in one record; a named subagent's reports, between
        # turns and in the middle of one; a message to that subagent; and a
        # message that failed to send.
        user(cross_session(peer, "first of two") + "\n" + cross_session(ids["va"], "second of two"),
             41, isMeta=True, uuid="g16"),
        tool_calls("calling the duck", 41, ("Agent", {"name": "duck", "prompt": "quack"}),
                   ("SendMessage", {"to": "duck", "message": "quack louder"}),
                   ("SendMessage", {"to": peer, "message": "lost in the post"}), uuid="g17"),
        user([{"type": "tool_result", "tool_use_id": "g17-2", "is_error": True,
               "content": "no such session"}], 41, uuid="g18"),
        user('Another Claude session sent a message:\n<agent-message from="duck">\nthe duck '
             "reports\n</agent-message>", 41, isMeta=True, uuid="g19"),
        {**absorbed(user('<agent-message from="rv-eval-parrot">\nthe parrot reports\n'
                         "</agent-message>"), 41), "uuid": "g20"},
        user("Another Claude session sent a message:\n<cross-session-message>\nfrom nobody\n"
             "</cross-session-message>", 41, isMeta=True, uuid="g21"),
        {**absorbed(user("also count the giraffe calves"), 40), "uuid": "g5"},
        {**absorbed(user(cross_session(peer, "the calves are in the east")), 39), "uuid": "g6"},
        tool_calls("starting a counter", 38,
                   ("mcp__ccd_session__start_session", {
                       "initiation": "user_asked", "title": "VG: 🧱 Count giraffe calves",
                       "prompt": "Count the calves."}),
                   ("mcp__ccd_session__start_session", {
                       "initiation": "own_initiative", "title": "🐞 Mend the fence",
                       "prompt": "Mend the fence."}),
                   ("mcp__ccd_session_mgmt__set_session_title", {
                       "session_id": "self", "title": "🧱 giraffe counting"}), uuid="g7"),
        user([{"type": "tool_result", "tool_use_id": "g7-0", "content": "giraffe started"}], 37,
             uuid="g8"),
        {**notice("a1b2c3d4e5f6a7b8c", 36), "uuid": "g9"},
        user("<bash-input>giraffes</bash-input>", 36, uuid="g10"),
        assistant("the giraffes are mapped", minutes_ago=35, uuid="g11")]
    transcript(uuid(3055), older)
    transcript(uuid(2055), older[1:] + newer)
    # A second process naming the same session as the first.
    process(1, ids["vb"], "VB: 🟠 #10235 Highlight Jinja templates",
            os.path.join(HOME, "dev", "commonfabric"))
    # Copies of a session file set aside beside the real directory.
    desktop(1, "VB: 🧱 Stale backup title", folder=ORG + ".before-recover.abcd1234")
    desktop(99, "ℂFG: 🧱 Superseded copy", folder=ORG + ".superseded.Ab12Cd")
    # The same session in a second account, and a file that is not JSON.
    desktop(2, "VA: 🧱 An older copy", account=OTHER_ACCOUNT, lastActivityAt=idle)
    with open(os.path.join(SUPPORT, ACCOUNT, ORG, "local_broken.json"), "w") as handle:
        handle.write("{")
    # A file deleted between listing the directory and reading it.
    os.symlink(os.path.join(HOME, "nowhere"),
               os.path.join(SUPPORT, ACCOUNT, ORG, "local_deleted.json"))

    os.makedirs(os.path.join(HOME, ".codex"))
    database = sqlite3.connect(os.path.join(HOME, ".codex", "state_5.sqlite"))
    database.execute("CREATE TABLE threads (id TEXT, cwd TEXT, name TEXT, archived INTEGER, "
                     "source TEXT, rollout_path TEXT, model TEXT, updated_at_ms INTEGER, "
                     "created_at_ms INTEGER, reasoning_effort TEXT)")
    database.executemany("INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
        (tid, "/w", name, archived, source,
         rollout(tid, ending, hours, **{"codex-open": {"said": "where is the zebra?"},
                                        "codex-archived": {"said": "an old zebra"},
                                        "1a2b3c4d-codex": {"replied": "a zebra crossing"},
                                        "codex-talks": CODEX_TALKS}.get(tid, {})), "gpt",
         NOW_MS - hours * HOUR_MS, NOW_MS - (hours + 1) * HOUR_MS, "high")
        for tid, name, archived, source, ending, hours in [
            ("codex-open", "ℂEJ: 🐤 Codex takes EJ too", 0, "vscode", "task_complete", 1),
            ("codex-archived", "VB: 🪻 Old", 1, "vscode", "task_complete", 14),
            ("codex-sub", "VB: helper", 0, '{"subagent": "review"}', "task_complete", 15),
            ("1a2b3c4d-codex", "🐤 Unrelated thread", 0, "vscode", "turn_aborted", 13),
            ("codex-untitled", "", 0, "vscode", "task_complete", 16),
            ("codex-paused", "⏸️ Paused Codex work", 0, "vscode", "task_complete", 17),
            # Without U+FE0F, unlike the ⏸️ titles, so both forms are skipped.
            ("codex-remote", "\U0001f6f0 Relay hub", 0, "vscode", "task_complete", 18),
            # A quit aborts every thread's turn in the same second.
            ("codex-quit-a", "🧱 Working when Codex quit", 0, "vscode", "turn_aborted", 20),
            ("codex-quit-b", "🧱 Also working when Codex quit", 0, "vscode", "turn_aborted", 20),
            ("codex-talks", "🪻 Talked to threads", 1, "vscode", "task_complete", 2),
        ]])
    # A thread whose transcript has been deleted, and one whose transcript
    # Codex compressed, keeping the uncompressed path in its database.
    zipped = rollout("codex-zipped", "task_complete", 30, said="a zipped okapi")
    with open(zipped, "rb") as source, open(zipped + ".zst", "wb") as target:
        target.write(compression.zstd.compress(source.read()))
    os.remove(zipped)
    database.executemany("INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
        (tid, "/w", title, 1, "vscode", path, "gpt", NOW_MS, NOW_MS, "high")
        for tid, title, path in (
            ("codex-lost", "🪻 Lost its transcript",
             os.path.join(HOME, ".codex", "sessions", "deleted.jsonl")),
            ("codex-zipped", "🪻 Compressed", zipped))])
    database.commit()
    database.close()
    return ids


IDS = build()
os.environ["HOME"] = HOME
sys.dont_write_bytecode = True
_loader = importlib.machinery.SourceFileLoader("agent_sessions", TOOL)
agent_sessions = importlib.util.module_from_spec(
    importlib.util.spec_from_loader("agent_sessions", _loader))
_loader.exec_module(agent_sessions)

gate = agent_sessions.gate


def ref(sid):
    """How JSON output names a fixture session."""
    harness = ("claude-desktop" if sid.startswith("local_")
               else "codex" if "codex" in sid else "claude-cli")
    return {"harness": harness, "id": sid}


def invoke(*argv):
    """The tool's standard output, standard error, and exit status."""
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            agent_sessions.main(list(argv))
        except SystemExit as exit:
            code = exit.code
    return out.getvalue(), err.getvalue(), code


def run(*argv):
    """The tool's JSON output and exit status for a command line."""
    out, _, code = invoke("--json", *argv)
    return json.loads(out) if out else None, code


def text(*argv):
    return invoke(*argv)[0]


class Titles(unittest.TestCase):
    def test_worktrees_state_and_bases(self):
        title = agent_sessions.parse_title("ℂEJ, VA: 📚 (ℂFG, labs-VB) Split it")
        self.assertEqual(title.worktrees, {("cfs", "EJ"), ("labs", "VA")})
        self.assertEqual(title.state, "📚")
        self.assertEqual(title.bases, [("cfs", "FG"), ("labs", "VB")])
        self.assertEqual(title.unrecognised, [])

    def test_worktree_with_a_dot(self):
        title = agent_sessions.parse_title(
            "VA, fbrc.social-E0: 📚 (fbrc.social-E1) Move jobs")
        self.assertEqual(title.worktrees, {("labs", "VA"), ("fbrc.social", "E0")})
        self.assertEqual(title.state, "📚")
        self.assertEqual(title.bases, [("fbrc.social", "E1")])
        self.assertEqual(title.unrecognised, [])
        title = agent_sessions.parse_title("VA, fbrc-social-E0: 🧱 Move jobs")
        self.assertEqual(title.worktrees, {("labs", "VA")})
        self.assertEqual(title.unrecognised, ["fbrc-social-E0"])

    def test_instances(self):
        title = agent_sessions.parse_title("VA, Dogfood, fishfood-1: 📚 (fishfood) Update it")
        self.assertEqual(title.worktrees, {("labs", "VA"), ("dogfood", "dogfood")})
        self.assertEqual(title.bases, [("fishfood", "fishfood")])
        self.assertEqual(title.unrecognised, ["fishfood-1"])

    def test_no_worktrees(self):
        title = agent_sessions.parse_title("⏸️ Owner attestation (draft)")
        self.assertEqual((title.worktrees, title.state, title.bases), (set(), "\u23f8", []))

    def test_parentheses_only_list_bases_when_stacked(self):
        title = agent_sessions.parse_title("VA: 🧱 (VB) not stacked")
        self.assertEqual((title.state, title.bases), ("🧱", []))
        self.assertEqual(agent_sessions.parse_title("📚 Android photos").bases, [])

    def test_no_state(self):
        for title in ("VA: #12 fix it", "Plain words", "<>: odd", "VA: , list"):
            self.assertEqual(agent_sessions.parse_title(title).state, "", title)

    def test_unrecognised_items(self):
        title = agent_sessions.parse_title("𝛌G3, #12, VA: 📚 (nowhere) Work")
        self.assertEqual(title.worktrees, {("labs", "VA")})
        self.assertEqual(title.unrecognised, ["𝛌G3", "nowhere"])


class Reading(unittest.TestCase):
    def test_damaged_and_duplicated_files_are_reported(self):
        _, err, code = invoke("list")
        self.assertEqual(code, 0)
        self.assertIn("skipping %s" % os.path.join(SUPPORT, ACCOUNT, ORG, "local_broken.json"),
                      err)
        self.assertIn("%s has more than one file" % IDS["va"], err)

    def test_a_failing_gate_reports_on_standard_error(self):
        broken = os.path.join(HOME, ".codex", "state_9.sqlite")
        with open(broken, "w") as handle:
            handle.write("not a database")
        gate.live_sessions.cache_clear()
        self.addCleanup(gate.live_sessions.cache_clear)
        self.addCleanup(os.remove, broken)
        out, err, code = invoke("--json", "list")
        self.assertEqual(out, "")
        self.assertEqual(err, "")
        self.assertRegex(code, r"^agent-sessions: the spawn gate could not list the live "
                               r"sessions: The Codex thread list in \S+state_9.sqlite could "
                               r"not be read, .*: file is not a database$")

    def test_transcript_tail(self):
        data = "".join('{"n": %d}\n' % n for n in range(100)).encode() + b'{"n": 1'
        start, records = agent_sessions.split_tail(data, 30)
        self.assertEqual(records, [{"n": 97}, {"n": 98}, {"n": 99}])
        self.assertEqual(data[start:start + 9], b'{"n": 97}')
        self.assertEqual(agent_sessions.split_tail(data, 1 << 16),
                         (0, [{"n": n} for n in range(100)]))


class Listing(unittest.TestCase):
    def test_default_lists_current_sessions_once(self):
        rows, code = run("list")
        self.assertEqual(code, 0)
        ids = [row["id"] for row in rows]
        self.assertEqual(len(ids), len(set(ids)))
        for key in ("vb", "va", "dormant", "unguarded", "limit", "terminal-1", "terminal-2"):
            self.assertIn(IDS[key], ids)
        self.assertIn("codex-open", ids)
        for absent in (IDS["archived"], "codex-archived", "codex-sub", "local_" + uuid(99)):
            self.assertNotIn(absent, ids)
        vb = next(row for row in rows if row["id"] == IDS["vb"])
        self.assertEqual(vb["title"], "VB: 🟠 #10235 Highlight Jinja templates")
        self.assertEqual(vb["status"], "running")
        self.assertEqual(vb["cliSessionId"], uuid(1001))
        restarted = next(row for row in rows if row["id"] == IDS["restarted"])
        self.assertEqual(restarted["cliSessionId"], uuid(2024))
        lags = next(row for row in rows if row["id"] == IDS["record-lags"])
        self.assertEqual(lags["cliSessionId"], uuid(1056))
        codex = next(row for row in rows if row["id"] == "codex-open")
        self.assertIsNone(codex["cliSessionId"])

    def test_archived_and_untitled_but_never_backups_or_subagents(self):
        def ids(*argv):
            return {row["id"] for row in run("list", *argv)[0]}
        archived, untitled = ids("--include-archived"), ids("--include-untitled")
        both = ids("--include-archived", "--include-untitled")
        self.assertEqual((archived - ids(), untitled - ids()),
                         ({IDS["archived"], IDS["archived-moved"], IDS["proposed-archived"],
                           "codex-archived", "codex-talks", "codex-lost",
                           "codex-zipped"}, {"codex-untitled"}))
        self.assertEqual(both, archived | untitled)
        for absent in ("codex-sub", "local_" + uuid(99)):
            self.assertNotIn(absent, both)

    def test_statuses(self):
        status = {row["id"]: row["status"]
                  for row in run("list", "--include-archived", "--include-untitled")[0]}
        self.assertEqual(status[IDS["va"]], "running")
        self.assertEqual(status[IDS["dormant"]], "dormant")
        self.assertEqual(status[IDS["archived"]], "archived")
        self.assertEqual(status["codex-open"], "open")
        self.assertEqual(status["codex-archived"], "archived")
        self.assertEqual(status["codex-untitled"], "untitled")
        self.assertNotIn("codex-untitled", {row["id"] for row in run("list")[0]})

    def test_filters(self):
        def ids(*argv):
            return {row["id"] for row in run("list", *argv)[0]}
        self.assertEqual(ids("--state", "📚"), {IDS["va"], IDS["stacked-dangling"],
                                                 IDS["waiting"], IDS["unlisted"],
                                                 IDS["stacked-two"], IDS["stacked-main"]})
        self.assertEqual(ids("--mode", "bypassPermissions"), {IDS["dormant"]})
        self.assertEqual(ids("--grep", "GIZMO"), {IDS["unguarded"]})
        self.assertEqual(ids("--grep", "terraform|jinja"), {IDS["va"], IDS["vb"]})
        self.assertEqual(ids("--grep", "no such words"), set())

    def test_text_line_has_status_harness_id_title_and_mode(self):
        line = next(l for l in text("list").splitlines() if IDS["dormant"] in l)
        self.assertRegex(line, r'^dormant +claude-desktop +%s +"VA, V5: ⏸️ Paused work" +'
                               r'\(bypassPermissions, claude-opus-5-5\)$' % IDS["dormant"])
        line = next(l for l in text("list").splitlines() if "codex-open" in l)
        self.assertRegex(line, r'^open +codex +codex-open +"ℂEJ: 🐤 Codex takes EJ too" +\(gpt\)$')

    def test_harnesses(self):
        def ids(*harnesses):
            return {row["id"] for row in run("list", *(
                part for harness in harnesses for part in ("--harness", harness)))[0]}
        everything = ids()
        codex = ids("codex")
        desktop, terminal = ids("claude-desktop"), ids("claude-cli")
        self.assertEqual(codex, {"codex-open", "1a2b3c4d-codex", "codex-paused", "codex-remote",
                                 "codex-quit-a", "codex-quit-b"})
        self.assertEqual(terminal, {IDS["terminal-1"], IDS["terminal-2"]})
        self.assertIn(IDS["vb"], desktop)
        self.assertEqual(ids("claude"), desktop | terminal)
        self.assertEqual(ids("codex", "claude-cli"), codex | terminal)
        self.assertEqual(everything, desktop | terminal | codex)
        self.assertEqual(invoke("list", "--harness", "gemini")[2], 2)

    def test_options_go_before_or_after_the_command(self):
        self.assertEqual(text("--json", "list"), text("list", "--json"))
        self.assertNotEqual(text("list"), text("list", "--json"))
        self.assertEqual(text(), text("list"))
        self.assertEqual(text("list", "--grep", "wake"), "")
        out, _, code = invoke("--help")
        self.assertEqual(code, 0)
        self.assertIn("{list,show,worktrees,check,free,wake,search,transcript,graph}", out)
        self.assertEqual(text("--include-archived", "list"), text("list", "--include-archived"))
        self.assertEqual(text("--include-untitled", "show", "--all"),
                         text("show", "--all", "--include-untitled"))
        for argv in (("check", "--include-archived"), ("list", "--all"), ("search", "x", "--all")):
            self.assertEqual(invoke(*argv)[2], 2, argv)
        for option in ("--include-archived", "--include-untitled"):
            self.assertIn("--include-archived and --include-untitled apply only to list, show "
                          "and transcript", invoke(option, "free", "labs")[1])


class Show(unittest.TestCase):
    def test_ids_of_every_harness(self):
        for query, found in ((IDS["va"], IDS["va"]), (IDS["va"][6:], IDS["va"]),
                             (IDS["va"][:14], IDS["va"]), (uuid(1002), IDS["va"]),
                             (uuid(1002)[:8], IDS["va"]), (uuid(1019), IDS["terminal-1"]),
                             ("codex-open", "codex-open")):
            rows, code = run("show", "--session", query)
            self.assertEqual(([row["id"] for row in rows], code), ([found], 0), query)
        [row], _ = run("show", "--session", IDS["vb"])
        self.assertEqual(row["harness"], "claude-desktop")
        [row], _ = run("show", "--session", uuid(1019))
        self.assertEqual(row["harness"], "claude-cli")

    def test_harness_narrows_the_names(self):
        # The names are ORed together; --harness narrows the result.
        rows, code = run("show", "--worktree", "ℂEJ", "--session", IDS["vb"])
        self.assertEqual(({row["id"] for row in rows}, code),
                         ({IDS["stacked-dangling"], "codex-open", IDS["vb"]}, 0))
        rows, code = run("show", "--worktree", "ℂEJ", "--session", IDS["vb"], "--harness", "codex")
        self.assertEqual([row["id"] for row in rows], ["codex-open"])
        self.assertIn("no session matches --session %s;" % IDS["vb"], code)
        self.assertEqual(run("show", "--session", "codex-open", "--harness", "claude")[0], [])

    def test_facts(self):
        [vb], _ = run("show", "--session", IDS["vb"])
        self.assertEqual(vb["worktrees"], ["VB"])
        self.assertEqual(vb["cliSessionIds"], [uuid(1001)])
        self.assertEqual(vb["processStatus"], "idle")
        self.assertIsInstance(vb["pid"], int)
        self.assertEqual(vb["lastTurn"], "finished")
        self.assertEqual(vb["transcripts"], [os.path.join(
            HOME, ".claude", "projects", "-x", uuid(1001) + ".jsonl")])
        [limit], _ = run("show", "--session", IDS["limit"])
        self.assertEqual((limit["lastTurn"], limit["lastTurnWhy"]),
                         ("interrupted", "an API error: You've hit your limit"))
        self.assertRegex(vb["lastActivity"], r"^\d{4}-\d\d-\d\dT\d\d:\d\dZ$")
        [va], _ = run("show", "--session", IDS["va"])
        self.assertEqual((va["state"], va["stackedOn"]), ("📚", ["VB"]))
        self.assertEqual(va["spawnedFrom"], "local_parent")
        [restarted], _ = run("show", "--session", IDS["restarted"])
        self.assertEqual(restarted["cliSessionIds"], [uuid(2024), uuid(4024), uuid(3024)])
        self.assertEqual(restarted["lastTurn"], "finished")
        [unseen], _ = run("show", "--session", IDS["no-transcript"])
        self.assertEqual(unseen["transcripts"], [])

    def test_long_tail_without_messages(self):
        [row], _ = run("show", "--session", IDS["long-tail"])
        self.assertEqual(row["lastTurn"], "finished")
        for key in ("replayed", "replayed-then-shell", "replayed-twice", "absorbed",
                    "queued-replay", "old-launch-ended", "early-ends"):
            [row], _ = run("show", "--session", IDS[key])
            self.assertEqual(row["lastTurn"], "finished", key)

    def test_terminal_sessions(self):
        [row], _ = run("show", "--worktree", "VF")
        self.assertEqual((row["id"], row["status"], row["lastTurn"]),
                         (IDS["terminal-1"], "running", "finished"))
        self.assertEqual(row["transcripts"], [os.path.join(
            HOME, ".claude", "projects", "-x", uuid(1019) + ".jsonl")])

    def test_working_directory_claims(self):
        [row], _ = run("show", "--session", IDS["by-directory"])
        self.assertEqual(row["worktrees"], ["VE"])
        self.assertEqual({r["id"] for r in run("show", "--worktree", "VE")[0]},
                         {IDS["by-directory"]})

    def test_by_worktree(self):
        def ids(query):
            return {row["id"] for row in run("show", "--worktree", query)[0]}
        self.assertEqual(ids("VB"), {IDS["vb"], IDS["va"]})
        self.assertEqual(ids("labs VB"), ids("VB"))
        self.assertEqual(ids("INFRAE0"), {IDS["infra-1"], IDS["infra-2"]})
        self.assertEqual(ids("ℂEJ"), {IDS["stacked-dangling"], "codex-open"})
        for query in ("fbrc.social-E0", "fbrc.social E0",
                      os.path.join(HOME, "dev", "commonfabric", "fbrc.social", "E0")):
            self.assertEqual(ids(query), {IDS["dotted"]}, query)
        self.assertEqual(ids("fbrc.social-E1"), set())
        self.assertEqual(ids(os.path.join(HOME, "dev", "contraptions")), {IDS["unguarded"]})
        for query in ("fishfood", "Fishfood", "~/dev/commonfabric/fishfood",
                      "~/dev/commonfabric/fishfood/cfs"):
            self.assertEqual(ids(query), {IDS["fishfood"], IDS["in-fishfood"]}, query)
        self.assertEqual(ids("dogfood"), {IDS["dogfood"]})

    def test_cards_are_facts_and_not_claims(self):
        def ids(query):
            return {row["id"] for row in run("show", "--worktree", query)[0]}
        self.assertEqual(ids("EN"), set())
        self.assertEqual(ids("VG"), {IDS["terminal-2"]})
        [row], _ = run("show", "--session", IDS["proposes-dormant"])
        self.assertEqual(row["cards"], [{"id": "task_again", "title": "ℂEN: 🐞 Take it too"}])
        [row], _ = run("show", "--include-archived", "--session", IDS["proposed-archived"])
        self.assertEqual(row["cards"], [])

    def test_by_main_worktree(self):
        def ids(query):
            return {row["id"] for row in run("show", "--worktree", query)[0]}
        for query in ("labs", "~/dev/commonfabric/labs/root", os.path.join(LABS, "root", "docs")):
            self.assertEqual(ids(query), {IDS["reads-cfs-2"], IDS["in-labs-root"]}, query)
        self.assertEqual(ids("cfs"), {IDS["reads-cfs-1"], IDS["reads-cfs-2"],
                                      IDS["stacked-main"]})
        self.assertEqual(ids("infra"), {IDS["reads-dormant"]})
        self.assertEqual(ids("weaver"), set())
        [row], _ = run("show", "--session", IDS["reads-cfs-2"])
        self.assertEqual((row["worktrees"], row["unrecognised"]), (["cfs", "labs"], []))
        [row], _ = run("show", "--session", IDS["in-labs-root"])
        self.assertEqual(row["worktrees"], ["labs"])

    def test_a_short_name_is_read_in_the_kind_given(self):
        self.assertEqual({row["id"] for row in run("show", "--worktree", "1a")[0]},
                         {IDS["digit"]})
        self.assertEqual({row["id"] for row in run("show", "--session", "1a")[0]},
                         {"1a2b3c4d-codex"})

    def test_a_name_or_all_is_needed(self):
        for argv in (("show",), ("show", "--all", "--session", IDS["va"]),
                     ("show", "--all", "--worktree", "VB")):
            _, err, code = invoke(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("show needs either --all or at least one of --session, --worktree", err)
        for option, value, error in (("--worktree", "nowhere at all",
                                      "'nowhere at all' names no worktree"),
                                     ("--worktree", "fishfood-1",
                                      "'fishfood-1' names no worktree"),
                                     ("--worktree", "land", "'land' names no worktree"),
                                     ("--worktree", "labs root",
                                      "'labs root' names no worktree"),
                                     ("--session", "", "an ID cannot be empty"),
                                     ("--session", "local_", "an ID cannot be empty"),
                                     ):
            _, err, code = invoke("show", option, value)
            self.assertEqual(code, 2, (option, value))
            self.assertIn(error, err)

    def test_some_names_match_and_some_do_not(self):
        rows, code = run("show", "--session", IDS["va"], "--session", "zzz")
        self.assertEqual([row["id"] for row in rows], [IDS["va"]])
        self.assertIn("no session matches --session zzz;", code)

    def test_earlier_claude_code_sessions(self):
        for cli in (uuid(2024), uuid(3024), uuid(4024)):
            self.assertEqual([row["id"] for row in run("show", "--session", cli)[0]],
                             [IDS["restarted"]], cli)

    def test_each_session_once(self):
        rows, _ = run("show", "--worktree", "VA", "--worktree", "V5", "--session", IDS["dormant"])
        ids = [row["id"] for row in rows]
        self.assertEqual(sorted(ids), sorted({IDS["va"], IDS["dormant"], IDS["infra-2"],
                                              IDS["stacked-two"]}))

    def test_text(self):
        # Sessions come in the order list prints them, not that of the names.
        out = text("show", "--session", IDS["vb"], "--session", IDS["va"])
        self.assertIn("\n\nharness: claude-desktop\nid: %s\n" % IDS["vb"], out)
        self.assertTrue(out.startswith("harness: claude-desktop\nid: %s\n" % IDS["va"]))
        self.assertIn('worktrees: ["VB"]\n', out)
        self.assertNotIn("permissionMode: None", out)

    def test_archived_and_untitled_only_when_included(self):
        self.assertEqual(run("show", "--session", IDS["archived"])[1],
                         "agent-sessions: no session matches --session %s; --include-archived "
                         "includes archived sessions; --include-untitled includes untitled "
                         "Codex threads" % IDS["archived"])
        [row], code = run("show", "--include-archived", "--session", IDS["archived"])
        self.assertEqual((code, row["status"]), (0, "archived"))
        self.assertEqual(run("show", "--include-archived", "--session", "codex-untitled")[1],
                         "agent-sessions: no session matches --session codex-untitled; "
                         "--include-untitled includes untitled Codex threads")
        [row], code = run("show", "--include-untitled", "--session", "codex-untitled")
        self.assertEqual((code, row["status"]), (0, "untitled"))

    def test_filters_narrow_the_names(self):
        self.assertEqual([row["id"] for row in run("show", "--session", IDS["va"],
                                                   "--state", "📚")[0]], [IDS["va"]])
        rows, complaint = run("show", "--session", IDS["va"], "--state", "🧱", "--mode", "auto",
                              "--grep", "terraform", "--include-archived", "--include-untitled")
        self.assertEqual((rows, complaint), ([], (
            "agent-sessions: no session matches --session %s; --state, --mode and --grep leave "
            "out the sessions that do not match" % IDS["va"])))
        self.assertEqual(run("show", "--session", IDS["va"], "--harness", "codex",
                             "--include-archived", "--include-untitled")[1],
                         "agent-sessions: no session matches --session %s; --harness leaves out "
                         "the sessions that do not match" % IDS["va"])

    def test_all_shows_what_list_lists(self):
        # show --all prints the sessions that list prints with the same
        # options, in the same order.
        for argv in ((), ("--harness", "codex"), ("--state", "📚"), ("--mode", "bypassPermissions"),
                     ("--include-archived", "--grep", "zebra|old"), ("--include-untitled",)):
            listed = [row["id"] for row in run("list", *argv)[0]]
            shown, code = run("show", "--all", *argv)
            self.assertEqual(([row["id"] for row in shown], code), (listed, 0), argv)
            self.assertTrue(listed, argv)
        self.assertEqual(run("show", "--all", "--grep", "no such words"), ([], 0))

    def test_codex_thread(self):
        [row], _ = run("show", "--session", "codex-open")
        self.assertEqual((row["harness"], row["transcripts"]), ("codex", [os.path.join(
            HOME, ".codex", "sessions", "codex-open.jsonl")]))
        self.assertEqual((row["model"], row["effort"]), ("gpt", "high"))
        self.assertEqual(row["created"], agent_sessions.timestamp(NOW_MS - 2 * HOUR_MS))
        self.assertEqual(row["lastTurn"], "finished")

    def test_no_match(self):
        rows, code = run("show", "--session", "zzz", "--session", "yyy")
        self.assertEqual(rows, [])
        self.assertIn("no session matches --session zzz, --session yyy;", code)


class Worktrees(unittest.TestCase):
    def setUp(self):
        self.trees = {row["worktree"]: row for row in run("worktrees")[0]}

    def test_claimed_worktrees(self):
        self.assertEqual(set(self.trees), {"VA", "VB", "V5", "VC", "VD", "VE", "VF", "VG",
                                           "VH", "VZ", "EQ", "1A", "ℂEJ", "ℂFG", "ℂEG",
                                           "EN", "EO", "INFRAEN", "ℂEN", "INFRAE0", "fbrc.social-E0", "contraptions",
                                           "dogfood", "fishfood", "labs", "cfs", "infra",
                                           "deno", "fbrc.social"})

    def test_holders_are_the_gates(self):
        live = gate.live_sessions()
        for row in self.trees.values():
            kind, name, path = agent_sessions.resolve_worktree(row["worktree"])
            self.assertEqual({r["id"] for r in row["heldBy"]}, {s.host or s.id for s in live
                                                  if gate.holds(s, kind, name, path)}, row)

    def test_details(self):
        self.assertEqual(self.trees["VB"]["heldBy"], [ref(IDS["vb"])])
        self.assertEqual(self.trees["VB"]["stackedOnBy"], [ref(IDS["va"])])
        self.assertEqual(self.trees["VA"]["dormantClaims"], [ref(IDS["dormant"])])
        self.assertEqual(self.trees["ℂEJ"]["heldBy"], [ref(IDS["stacked-dangling"]),
                                                      ref("codex-open")])
        self.assertFalse(self.trees["ℂFG"]["exists"])
        self.assertTrue(self.trees["ℂEJ"]["exists"])
        self.assertEqual(self.trees["ℂFG"]["heldBy"], [])
        self.assertTrue(self.trees["fishfood"]["exists"])
        self.assertEqual(self.trees["dogfood"]["heldBy"], [ref(IDS["dogfood"])])
        self.assertEqual(self.trees["labs"]["path"], os.path.join(LABS, "root"))
        self.assertEqual({r["id"] for r in self.trees["cfs"]["heldBy"]},
                         {IDS["reads-cfs-1"], IDS["reads-cfs-2"]})
        self.assertEqual(self.trees["infra"]["dormantClaims"], [ref(IDS["reads-dormant"])])

    def test_cards(self):
        def cards(worktree):
            return [(row["id"], row["session"]) for row in self.trees[worktree]["cards"]]
        proposer, dormant = ref(IDS["proposes"]), ref(IDS["proposes-dormant"])
        self.assertEqual(cards("VG"), [("task_held", proposer)])
        self.assertEqual(cards("EN"), [("task_free", proposer)])
        self.assertEqual(cards("INFRAEN"), [("task_free", proposer)])
        self.assertEqual(cards("ℂEN"), [("task_twice", proposer), ("task_again", dormant)])
        self.assertEqual(cards("fbrc.social"), [("task_main", proposer)])
        self.assertEqual(cards("VA"), [])
        self.assertEqual(self.trees["EN"]["heldBy"], [])
        self.assertFalse(self.trees["INFRAEN"]["exists"])
        self.assertNotIn("EF", self.trees)
        self.assertNotIn("2B", self.trees)
        self.assertIn('EN  %s\n  named by the pending card "EN, INFRAEN: 🐞 Take free '
                      'worktrees" (task_free) of "🐤 Proposes work" (claude-desktop %s)\n'
                      % (os.path.join(LABS, "EN"), IDS["proposes"]), text("worktrees", "EN"))

    def test_query(self):
        rows, _ = run("worktrees", "VB", "labs V5", "EF")
        self.assertEqual([(row["worktree"], row["heldBy"]) for row in rows],
                         [("EF", []), ("V5", [ref(IDS["infra-2"])]), ("VB", [ref(IDS["vb"])])])
        self.assertEqual(run("worktrees", "VB", "nowhere at all")[1],
                         "agent-sessions: nowhere at all names no worktree")

    def test_text(self):
        out = text("worktrees", "VB", "VA", "ℂFG")
        self.assertIn('VB  %s\n  held by "VB: 🟠 #10235 Highlight Jinja templates" (claude-desktop '
                      '%s)\n  stacked on by "VA: 📚 (VB) Terraform templates in cf view" '
                      '(claude-desktop %s)\n' % (os.path.join(LABS, "VB"), IDS["vb"], IDS["va"]),
                      out)
        self.assertIn('; claimed without a running process by "VA, V5: ⏸️ Paused work" '
                      '(claude-desktop %s)' % IDS["dormant"], out)
        self.assertIn("(missing)\n  no session claims it\n", out)


class Check(unittest.TestCase):
    def test_problems(self):
        rows, code = run("check")
        self.assertEqual(code, 1)
        found = {}
        for row in rows:
            found.setdefault(row["problem"], []).append(row["text"])
        self.assertEqual(set(found), {"conflict", "missing", "unguarded", "unheld-base",
                                      "finished-base", "unrecognised", "unlisted-base",
                                      "lost-folder", "main-base", "card-conflict"})
        held, twice = sorted(found["card-conflict"])
        self.assertIn('VG is held by "VG: 🧱 Terminal two"', held)
        self.assertIn('; named by the pending card "VG: 🐞 Take a held worktree"', held)
        self.assertIn('ℂEN is named by the pending card "ℂEN: 🐞 Take a worktree" (task_twice) '
                      'of "🐤 Proposes work" (claude-desktop %s); the pending card '
                      '"ℂEN: 🐞 Take it too" (task_again)' % IDS["proposes"], twice)
        [missing_main] = [row for row in found["missing"] if row.startswith("deno ")]
        self.assertIn(IDS["reads-missing"], missing_main)
        [missing] = [row for row in found["missing"] if row != missing_main]
        self.assertIn('VZ is claimed by "VZ: 🧱 Gone worktree" (claude-desktop %s), but %s does '
                      'not exist' % (IDS["gone-worktree"], os.path.join(LABS, "VZ")), missing)
        conflicts = "\n".join(found["conflict"])
        self.assertIn("INFRAE0 is held by 2 sessions", conflicts)
        self.assertIn("ℂEJ is held by 2 sessions", conflicts)
        self.assertNotIn("VB", conflicts)
        self.assertIn("fishfood is held by 2 sessions", conflicts)
        self.assertNotIn("dogfood is held", conflicts)
        self.assertEqual(len(found["conflict"]), 3)
        self.assertEqual(len(found["unguarded"]), 1)
        self.assertIn("contraptions is claimed only by", found["unguarded"][0])
        bases = "\n".join(found["unheld-base"])
        self.assertIn("stacked on ℂFG, which no session claims, and", bases)
        self.assertIn("stacked on ℂEG", bases)
        self.assertIn('Waits on EQ" (claude-desktop %s) is stacked on EQ, which no session '
                      'claims\n' % IDS["stacked-two"], bases + "\n")
        self.assertNotIn("on VB", bases)
        self.assertNotIn("Waits on repositories", bases)
        self.assertEqual(found["main-base"], [
            '"📚 (cfs, fbrc.social) Waits on repositories" (claude-desktop %s) is stacked on '
            "%s, a main worktree, in which no session has work to wait for"
            % (IDS["stacked-main"], base) for base in ("cfs", "fbrc.social")])
        [finished] = found["finished-base"]
        self.assertIn('Waits on landed work" (claude-desktop %s) is stacked on VC' % IDS["waiting"],
                      finished)
        self.assertIn(IDS["merged"], finished)
        unrecognised = "\n".join(sorted(found["unrecognised"]))
        self.assertEqual(len(found["unrecognised"]), 2)
        self.assertIn("lists `𝛌G3`, which is no worktree", unrecognised)
        self.assertIn("lists `land`, which is no worktree", unrecognised)
        self.assertEqual(found["unlisted-base"], [
            '"📚 Android photos" (claude-desktop %s) is stacked, but its title lists no '
            "worktree it is stacked on" % IDS["unlisted"]])
        self.assertEqual(found["lost-folder"], [
            '"🧱 Moved away" (claude-desktop %s) works in %s, which no longer exists, so the '
            "app cannot deliver messages to it" % (IDS["moved"], os.path.join(HOME, "dev", "gone"))])

    def test_missing_claims(self):
        problems = agent_sessions.problems([agent_sessions.Session(
            "claude", "local_x", "ℂZZ: 🧱 Nowhere", HOME, None, {"isArchived": False})])
        self.assertEqual([kind for kind, _ in problems], ["missing", "unguarded"])
        present = [agent_sessions.Session("claude", "local_y", "VA: 🧱 Fine", HOME, None, {})]
        self.assertEqual([kind for kind, _ in agent_sessions.problems(present)], ["unguarded"])

    def test_stale_maintenance_locks(self):
        def lock(parent):
            path = os.path.join(parent, "root", ".git", "objects", "maintenance.lock")
            open(path, "w").close()
            self.addCleanup(os.remove, path)
            return path

        def reported():
            return sorted(row["text"] for row in run("check")[0] if row["problem"] == "stale-lock")

        # A repository inside a working tree is not looked at.
        nested = os.path.join(LABS, "EF", "nested")
        git("init", "-q", os.path.join(nested, "root"))
        self.addCleanup(shutil.rmtree, nested)
        lock(nested)

        def text_for(path, age):
            return ("%s is %s old and no process has it open, so git's automatic maintenance "
                    "does nothing in that repository" % (path, age))
        stale, held = lock(LABS), lock(os.path.join(HOME, "dev", "commonfabric", "cfs"))
        old = time.time() - 3 * 86400 - 60
        os.utime(stale, (old, old))
        with open(held, "a"):
            self.assertEqual(reported(), [text_for(stale, "3 days")])
        self.assertEqual(reported(), sorted([text_for(stale, "3 days"),
                                             text_for(held, "0 minutes")]))

    def test_locks_that_change_or_that_lsof_cannot_read(self):
        top = os.path.join(HOME, "lsof-cases")
        git("init", "-q", os.path.join(top, "repository"))
        self.addCleanup(shutil.rmtree, top)
        lock = os.path.join(top, "repository", ".git", "objects", "maintenance.lock")
        fake = os.path.join(top, "bin", "lsof")
        os.makedirs(os.path.dirname(fake))
        self.addCleanup(os.environ.__setitem__, "PATH", os.environ["PATH"])
        os.environ["PATH"] = os.path.dirname(fake) + os.pathsep + os.environ["PATH"]

        def outcome(script):
            """What repository_problems gives for a fresh lock while lsof runs
            `script`, whose fourth argument is the lock's path."""
            open(lock, "w").close()
            with open(fake, "w") as handle:
                handle.write("#!/bin/sh\n%s\n" % script)
            os.chmod(fake, 0o755)
            return [text if kind == "unchecked-lock" else kind
                    for kind, text in agent_sessions.repository_problems(top)]
        self.assertEqual(outcome("exit 1"), ["stale-lock"])
        self.assertEqual(outcome("echo $$"), [])
        self.assertEqual(outcome('rm "$4"; exit 1'), [])
        self.assertEqual(outcome('rm "$4"; echo "lsof: status error on $4" >&2; exit 1'), [])
        self.assertEqual(outcome('rm "$4"; touch "$4"; exit 1'), [])
        self.assertEqual(outcome("echo 'lsof: permission denied' >&2; exit 1"), [
            "%s exists, but lsof cannot tell whether a process has it open (exit status 1): "
            "lsof: permission denied" % lock])
        self.assertEqual(outcome("exit 2"), [
            "%s exists, but lsof cannot tell whether a process has it open (exit status 2): "
            "no message" % lock])

    def test_partial_clones(self):
        top = os.path.join(HOME, "dev", "partial-cases")
        self.addCleanup(shutil.rmtree, top)
        upstream = os.path.join(top, "upstream")
        git("init", "-q", "-b", "main", upstream)
        git("-C", upstream, "config", "uploadpack.allowFilter", "true")

        def commit(name):
            with open(os.path.join(upstream, name), "w") as handle:
                handle.write(name)
            git("-C", upstream, "add", name)
            git("-C", upstream, "commit", "-q", "-m", name)

        def clone(name):
            path = os.path.join(top, name)
            git("clone", "-q", "--no-local", "file://" + upstream, path)
            return path

        def missing(path):
            listing = subprocess.run(["git", "-C", path, "rev-list", "--objects", "--all",
                                      "--reflog", "--missing=print"],
                                     capture_output=True, text=True, check=True).stdout
            return [row for row in listing.splitlines() if row.startswith("?")]

        def reported():
            """The repositories that check reports, each with its problem's
            kind and description."""
            return {path: (row["problem"], row["text"]) for row in run("check")[0]
                    for path in (complete, partial, leftover, broken)
                    if row["text"].startswith(path + " ")
                    or row["text"].startswith("git cannot read the config of %s " % path)}

        commit("first")
        complete, partial, leftover, broken = (clone(name) for name in
                                               ("complete", "partial", "leftover", "broken"))
        commit("second")
        git("-C", complete, "fetch", "-q", "origin")
        git("-C", partial, "fetch", "-q", "--filter=blob:none", "origin")
        git("-C", leftover, "repack", "-q", "-a", "-d")
        [index] = glob.glob(os.path.join(leftover, ".git", "objects", "pack", "*.idx"))
        open(index.removesuffix(".idx") + ".promisor", "w").close()
        with open(os.path.join(broken, ".git", "config"), "a") as handle:
            handle.write("[broken\n")
        self.assertEqual(missing(partial), ["?" + subprocess.run(
            ["git", "-C", upstream, "rev-parse", "HEAD:second"],
            capture_output=True, text=True, check=True).stdout.strip()])

        fetch = ("`git rev-list --objects --all --reflog --missing=print | sed -n 's/^?//p' | "
                 "xargs -r git fetch %s`, repeated until `git rev-list --objects --all --reflog "
                 "--missing=print | grep '^?'` prints nothing")
        found = reported()
        self.assertEqual(set(found), {partial, leftover, broken})
        self.assertEqual(found[partial], ("partial-clone",
            "%s is marked as a partial clone, so it can lack objects that other sessions sharing "
            "it need: remote.origin.promisor is set to true in .git/config; "
            "remote.origin.partialclonefilter is set to blob:none in .git/config; 2 packs in "
            ".git/objects/pack have a .promisor file. To make it complete, run these commands in "
            "it, in order: %s; `git config --file .git/config --unset-all remote.origin.promisor`; "
            "`git config --file .git/config --unset-all remote.origin.partialclonefilter`; %s; "
            "`rm -f .git/objects/pack/*.promisor`; `git maintenance run --task=geometric-repack`."
            % (partial, fetch % "origin", fetch % "origin")))
        self.assertEqual(found[leftover], ("partial-clone",
            "%s is marked as a partial clone, so it can lack objects that other sessions sharing "
            "it need: 1 pack in .git/objects/pack has a .promisor file. To make it complete, run "
            "these commands in it, in order: %s, where REMOTE is the remote the objects came "
            "from; `rm -f .git/objects/pack/*.promisor`; "
            "`git maintenance run --task=geometric-repack`." % (leftover, fetch % "REMOTE")))
        kind, text = found[broken]
        self.assertEqual(kind, "unchecked-config")
        self.assertIn("(exit status 128): ", text)

        def repair(path, remote="origin"):
            """Runs the first command of each step of the report once, and
            then the repository is complete."""
            report = reported()[path][1].replace("REMOTE", remote)
            for step in report.partition("in order: ")[2].split("; "):
                subprocess.run(re.search("`([^`]+)`", step)[1], shell=True, cwd=path,
                               check=True, capture_output=True)
            self.assertEqual(missing(path), [])
            self.assertEqual(subprocess.run(["git", "-C", path, "fsck", "--connectivity-only"],
                                            capture_output=True).returncode, 0)
            self.assertNotIn(path, reported())
        repair(partial)
        # With nothing missing, nothing is fetched, so the remote-tracking
        # branch stays where it was.
        tracking = subprocess.run(["git", "-C", leftover, "rev-parse", "origin/main"],
                                  capture_output=True, text=True, check=True).stdout
        repair(leftover)
        self.assertEqual(subprocess.run(["git", "-C", leftover, "rev-parse", "origin/main"],
                                        capture_output=True, text=True, check=True).stdout,
                         tracking)
        # Settings and missing objects without .promisor files: the first
        # fetch, made while the filter is still set, writes a pack with a
        # .promisor file, which the report's commands then remove.
        commit("third")
        git("-C", leftover, "fetch", "-q", "--filter=blob:none", "origin")
        for marker in glob.glob(os.path.join(leftover, ".git", "objects", "pack", "*.promisor")):
            os.remove(marker)
        self.assertTrue(missing(leftover))
        repair(leftover)
        self.assertEqual(set(reported()), {broken})

        # A promisor setting that is false does not make a partial clone.
        git("-C", complete, "config", "remote.off.promisor", "false")
        with open(os.path.join(complete, ".git", "config"), "a") as handle:
            handle.write('[remote "empty"]\n\tpromisor =\n')
        self.assertNotIn(complete, reported())

        # extensions.partialclone names a remote by its value, and a
        # promisor setting with no value is true. With more than one remote
        # named, the report leaves the choice to the reader. A key set twice
        # is unset once, and settings from the environment are not the
        # repository's.
        git("-C", complete, "config", "extensions.partialclone", "origin")
        git("-C", complete, "config", "remote.other.promisor", "true")
        git("-C", complete, "config", "--add", "remote.other.promisor", "true")
        with open(os.path.join(complete, ".git", "config"), "a") as handle:
            handle.write('[remote "bare"]\n\tpromisor\n')
        self.addCleanup(os.environ.pop, "GIT_CONFIG_PARAMETERS")
        os.environ["GIT_CONFIG_PARAMETERS"] = "'remote.environment.promisor'='true'"
        self.assertEqual(reported()[complete], ("partial-clone",
            "%s is marked as a partial clone, so it can lack objects that other sessions sharing "
            "it need: extensions.partialclone is set to origin in .git/config; "
            "remote.other.promisor is set to true in .git/config; remote.other.promisor is set to "
            "true in .git/config; remote.bare.promisor is set in .git/config. To make it "
            "complete, run these commands in it, in order: %s, where REMOTE is bare or origin or "
            "other; `git config --file .git/config --unset-all extensions.partialclone`; "
            "`git config --file .git/config --unset-all remote.other.promisor`; "
            "`git config --file .git/config --unset-all remote.bare.promisor`; %s; "
            "`rm -f .git/objects/pack/*.promisor`; `git maintenance run --task=geometric-repack`."
            % (complete, fetch % "REMOTE", fetch % "REMOTE")))

    def test_duration(self):
        self.assertEqual([agent_sessions.duration(seconds)
                          for seconds in (-90000, 0, 59, 60, 3599, 7300, 86400, 3 * 86400 + 5)],
                         ["0 minutes", "0 minutes", "0 minutes", "1 minute", "59 minutes", "2 hours",
                          "1 day", "3 days"])

    def test_text(self):
        self.assertIn("conflict: INFRAE0 is held by 2 sessions: ", text("check"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            agent_sessions.command_check(argparse.Namespace(json=False), [])
        self.assertEqual(out.getvalue(), "no problems found\n")


class Free(unittest.TestCase):
    def test_free_worktrees(self):
        # 1A is claimed, EQ has a session stacked on it, EN is named by a
        # pending card, EK has uncommitted changes, EA and EH are not on upstream's main, and EZ is not a
        # repository. EF is named by an expired card and 2B by an archived
        # session's card, which are not pending.
        rows, code = run("free", "labs")
        self.assertEqual(code, 0)
        self.assertEqual([(row["worktree"], row["branch"], row["landed"]) for row in rows],
                         [("2B", "2b", True), ("EF", "ef", True)])

    def test_harness(self):
        def free(*harnesses):
            return [row["worktree"] for row in run("free", "labs", *(
                part for harness in harnesses for part in ("--harness", harness)))[0]]
        self.assertEqual(free("codex"), ["2B"])
        self.assertEqual(free("claude"), ["EF"])
        self.assertEqual(invoke("free", "labs", "--harness", "claude-desktop")[2], 2)
        self.assertEqual(free("codex", "claude"), free())

    def test_unlanded(self):
        rows, _ = run("free", "labs", "--unlanded")
        self.assertEqual([(row["worktree"], row["landed"]) for row in rows],
                         [("2B", True), ("EF", True), ("EA", False), ("EH", False)])
        self.assertIn("EH  %s  eh  (has commits that are not on main)"
                      % os.path.join(LABS, "EH"), text("free", "labs", "--unlanded"))

    def test_main_branch_of_origin_or_of_no_remote(self):
        self.assertEqual([row["worktree"] for row in run("free", "cfs")[0]], ["ℂEM"])
        self.assertEqual([row["worktree"] for row in run("free", "fbrc.social")[0]],
                         ["fbrc.social-E1"])
        self.assertEqual(text("free", "infra"), "no free infra worktrees\n")
        self.assertEqual([(row["worktree"], row["landed"])
                          for row in run("free", "infra", "--unlanded")[0]],
                         [("INFRAEP", False)])

    def test_prefix_and_other_repositories(self):
        self.assertEqual([row["worktree"] for row in run("free", "labs", "--prefix", "e")[0]],
                         ["EF"])
        for directory in ("contraptions", "dogfood", "fishfood"):
            self.assertEqual(run("free", directory)[1],
                             "agent-sessions: %s is not a repository with worktrees" % directory)

    def test_git_does_not_use_an_enclosing_repository(self):
        weaver = os.path.join(os.path.dirname(LABS), "weaver")
        git("init", "-q", weaver)
        self.addCleanup(shutil.rmtree, os.path.join(weaver, ".git"))
        self.assertIn("agent-sessions: cannot list the worktrees of %s: "
                      % os.path.join(weaver, "root"), run("free", "weaver", "--prefix", "E")[1])

    def test_suggests_a_worktree_to_create(self):
        def free(*argv):
            return [(row["worktree"], row["exists"]) for row in run("free", *argv)[0]]
        # V0 is the first code that starts with V, and has no directory.
        self.assertEqual(free("labs", "--prefix", "v"), [("V0", False)])
        self.assertEqual(run("free", "labs", "--prefix", "V")[0][0],
                         {"worktree": "V0", "path": os.path.join(LABS, "V0"),
                          "exists": False, "branch": None, "landed": None})
        self.assertEqual(text("free", "labs", "--prefix", "v"),
                         "V0  %s  (does not exist yet)\n" % os.path.join(LABS, "V0"))
        # F0 is still a worktree as far as git knows, though git spells it f0.
        self.assertEqual(free("labs", "--prefix", "F"), [("F1", False)])
        # The main worktree of weaver is not a repository, and Deno's does not
        # exist.
        for repository, root in (("weaver", os.path.join(os.path.dirname(LABS), "weaver")),
                                 ("deno", os.path.join(HOME, "dev", "denoland"))):
            self.assertIn("agent-sessions: cannot list the worktrees of %s: "
                          % os.path.join(root, "root"),
                          run("free", repository, "--prefix", "E")[1])
        self.assertEqual(text("free", "deno"), "no free deno worktrees\n")
        self.assertEqual(free("labs", "--prefix", "3"), [("30", False)])
        self.assertEqual(free("labs", "--prefix", "3", "--harness", "codex"), [("30", False)])
        self.assertEqual(free("labs", "--prefix", "e2"), [("E2", False)])
        # A free worktree on main means there is no suggestion; one that is
        # not on main does not.
        self.assertEqual(free("labs", "--prefix", "e"), [("EF", True)])
        self.assertEqual(free("cfs", "--prefix", "e"), [("ℂEM", True)])
        self.assertEqual(free("infra", "--prefix", "e", "--unlanded"),
                         [("INFRAEP", True), ("INFRAE1", False)])
        # VZ is claimed though it does not exist, EO is named by a pending
        # card, F0 is listed by git, EZ is a directory that is not a worktree,
        # and codes that start with 3 are set aside for Codex.
        for prefix, *more in (("VZ",), ("eo",), ("f0",), ("ez",), ("3", "--harness", "claude")):
            self.assertEqual(text("free", "labs", "--prefix", prefix, *more),
                             "no free labs worktrees\n", prefix)
        for prefix in ("VZZ", "?", "ß"):
            _, err, code = invoke("free", "labs", "--prefix", prefix)
            self.assertEqual(code, 2, prefix)
            self.assertIn("%r does not start a worktree code" % prefix, err)


class Cache(unittest.TestCase):
    def test_changed_files_are_read_again(self):
        path = os.path.join(SUPPORT, ACCOUNT, ORG, IDS["unguarded"] + ".json")
        with open(path, encoding="utf-8") as handle:
            original = json.load(handle)
        self.addCleanup(write, path, original)
        before = {row["id"]: row["title"] for row in run("list")[0]}
        self.assertEqual(before[IDS["unguarded"]], "contraptions: ✅ Finished tool")
        self.assertTrue(os.path.exists(agent_sessions.CACHE))
        write(path, {**original, "title": "contraptions: 🧱 Renamed"})
        after = {row["id"]: row["title"] for row in run("list")[0]}
        self.assertEqual(after[IDS["unguarded"]], "contraptions: 🧱 Renamed")
        self.assertEqual({k: v for k, v in after.items() if k != IDS["unguarded"]},
                         {k: v for k, v in before.items() if k != IDS["unguarded"]})

    def test_cache_written_for_other_fields_is_ignored(self):
        run("list")
        with open(agent_sessions.CACHE, encoding="utf-8") as handle:
            saved = json.load(handle)
        for entry in saved["files"].values():
            entry[1]["title"] = "stale"
        saved["fields"] = ["title"]
        write(agent_sessions.CACHE, saved)
        titles = [row["title"] for row in run("list")[0]]
        self.assertNotIn("stale", titles)
        write(agent_sessions.CACHE, "not a cache")
        self.assertEqual([row["title"] for row in run("list")[0]], titles)


class LastTurn(unittest.TestCase):
    def verdict(self, records, started=None, done=False):
        return agent_sessions.turn_verdict(records, started, done)

    def test_finished(self):
        self.assertEqual(self.verdict(FINISHED), ("finished", ""))
        for stop in ("refusal", "max_tokens", "stop_sequence"):
            self.assertEqual(self.verdict([user("go"), assistant("no", stop=stop)]),
                             ("finished", ""), stop)

    def test_interrupted_endings(self):
        for records, why in [
            ([user("go"), assistant("Overloaded", isApiErrorMessage=True)],
             "an API error: Overloaded"),
            ([user("go"), assistant("No response requested.", stop="stop_sequence")],
             "the harness cut its turn short"),
            ([user("go"), assistant("running", stop="tool_use")], "a tool call never returned"),
            ([user("go"), assistant("half", stop=None)], "its reply stopped partway"),
            ([user("go"), launched("b1", 5)], "it never replied to a tool result"),
            (FINISHED + [user("and now this")], "it never replied to its last message"),
        ]:
            self.assertEqual(self.verdict(records), ("interrupted", why), records)

    def test_stopped(self):
        self.assertEqual(self.verdict([user("go"), user("[Request interrupted by user]")]),
                         ("stopped", ""))

    def test_notifications(self):
        unanswered = ("interrupted", "it never replied to its last message")
        for earlier, last, verdict in [
            (hand_back("a1", 10), notice("a1"), ("finished", "")),
            (notice("b1", 10), notice("b1"), ("finished", "")),
            (monitor_event("b1", 10), notice("b1"), unanswered),
            (monitor_event("b1", 10), monitor_event("b1"), unanswered),
            (hand_back("a1", 10), notice("a2"), unanswered),
            (hand_back("a1", 10), hand_back("a1"), unanswered),
        ]:
            records = [earlier, assistant("seen", minutes_ago=9)] + FINISHED + [last]
            self.assertEqual(self.verdict(records), verdict, (earlier, last))

    def test_failed_tasks_end(self):
        records = [user("go", 70), launched("b1", 60), notice("b1", 10, "failed"),
                   assistant("it failed; fixed", minutes_ago=9)]
        self.assertEqual(self.verdict(records), ("finished", ""))

    def test_hand_backs_that_quote_a_killed_status(self):
        quoting = user('<agent-message from="a3">\nThe task said <status>killed</status>.\n'
                       "</agent-message>", 1)
        unanswered = ("interrupted", "it never replied to its last message")
        self.assertEqual(self.verdict(FINISHED + [quoting]), unanswered)
        self.assertEqual(self.verdict(FINISHED + [quoting], done=True), unanswered)
        self.assertEqual(self.verdict(FINISHED + [queue("enqueue", 1, message_of(quoting))]),
                         ("interrupted", "a message queued for it was never delivered"))

    def test_finished_work_does_not_hide_messages(self):
        kill = notice("b5", 1, "killed")
        self.assertEqual(self.verdict(FINISHED + [user("please also fix X", 2), kill], done=True),
                         ("interrupted", "it never replied to its last message"))
        queued = FINISHED + [queue("enqueue", 2, "please also fix X"),
                             queue("enqueue", 1, kill["message"]["content"])]
        self.assertEqual(self.verdict(queued, done=True),
                         ("interrupted", "a message queued for it was never delivered"))
        self.assertEqual(self.verdict(FINISHED + [kill], done=True), ("finished", ""))

    def test_killed_tasks(self):
        killed = ("interrupted", agent_sessions.KILLED)
        for status in ("killed", "stopped"):
            notice_text = ("<task-notification>\n<task-id>b4</task-id>\n<status>%s</status>\n"
                           "</task-notification>" % status)
            self.assertEqual(self.verdict(FINISHED + [user(notice_text)]), killed)
            self.assertEqual(self.verdict(FINISHED + [queue("enqueue", 1, notice_text)]), killed)
            stop = {"type": "tool_use", "id": "s", "name": "TaskStop", "input": {"task_id": "b4"}}
            own = [user("go", 10), {**assistant("stopping"), "message": {
                "role": "assistant", "stop_reason": "tool_use", "content": [stop]}},
                   user([{"type": "tool_result", "tool_use_id": "s", "content": "ok"}], 3),
                   assistant("done", minutes_ago=2)]
            self.assertEqual(self.verdict(own + [user(notice_text, 1)]), ("finished", ""))
            self.assertEqual(self.verdict(own + [queue("enqueue", 1, notice_text)]),
                             ("finished", ""))

    def test_queued_messages(self):
        self.assertEqual(self.verdict(FINISHED + [queue("enqueue")]),
                         ("interrupted", "a message queued for it was never delivered"))
        delivered = [queue("enqueue", 3, "do X"), queue("dequeue", 3), user("do X", 2),
                     assistant("done X", minutes_ago=1)]
        self.assertEqual(self.verdict(FINISHED + delivered), ("finished", ""))
        # An app that quits takes queued messages and delivers none of them.
        self.assertEqual(self.verdict(FINISHED + delivered[:2]),
                         ("interrupted", "a message queued for it was never delivered"))
        self.assertEqual(self.verdict(FINISHED + [queue("remove"), queue("enqueue")]),
                         ("interrupted", "a message queued for it was never delivered"))
        earlier = [user("go"), queue("enqueue"), assistant("done"), queue("enqueue"),
                   queue("dequeue")]
        self.assertEqual(self.verdict(earlier),
                         ("interrupted", "a message queued for it was never delivered"))
        self.assertEqual(self.verdict([user("go"), queue("enqueue"), assistant("done")]),
                         ("finished", ""))
        repeat = notice("a1")["message"]["content"]
        answered = [hand_back("a1", 10), assistant("seen", minutes_ago=9)] + FINISHED
        self.assertEqual(self.verdict(answered + [queue("enqueue", content=repeat)]),
                         ("finished", ""))
        self.assertEqual(self.verdict(answered + [
            queue("enqueue", content="do X"), queue("enqueue", content=repeat),
            queue("remove", content=repeat)]),
            ("interrupted", "a message queued for it was never delivered"))
        self.assertEqual(self.verdict(FINISHED + [queue("enqueue", content="do X"),
                                                  queue("remove", content="something else")]),
                         ("interrupted", "a message queued for it was never delivered"))
        self.assertEqual(self.verdict(FINISHED + [queue("enqueue", content="do X"),
                                                  queue("remove", content="do X")]),
                         ("finished", ""))

    def test_background_tasks(self):
        killed = ("interrupted", agent_sessions.KILLED)
        recent = [user("go", 70), launched("b1", 60), assistant("waiting", minutes_ago=59)]
        self.assertEqual(self.verdict(recent), killed)
        self.assertEqual(self.verdict(recent, done=True), ("finished", ""))
        self.assertEqual(self.verdict(recent + [notice("b1"), assistant("ok", minutes_ago=1)]),
                         ("finished", ""))
        stop = {"type": "tool_use", "id": "s", "name": "TaskStop", "input": {"task_id": "b1"}}
        stopped = recent[:-1] + [{**assistant("stopping"), "message": {
            "role": "assistant", "stop_reason": "end_turn", "content": [stop]}}]
        self.assertEqual(self.verdict(stopped), ("finished", ""))
        old = [user("go", 800), launched("b1", 790), assistant("waiting", minutes_ago=789)]
        self.assertEqual(self.verdict(old), killed)
        self.assertEqual(self.verdict(recent, NOW - datetime.timedelta(minutes=30)), killed)
        self.assertEqual(self.verdict(recent, NOW - datetime.timedelta(minutes=90)),
                         ("finished", ""))
        # Output that quotes a launch, such as a listing of a transcript, starts
        # no task.
        quoted = user([{"type": "tool_result", "tool_use_id": "t", "content":
                        "Monitor started (task b9, persistent)"}], 60)
        self.assertEqual(self.verdict([user("go", 70), quoted, assistant("ok", minutes_ago=59)]),
                         ("finished", ""))

    def test_reports_read_with_task_output(self):
        read = user([{"type": "tool_result", "tool_use_id": "t", "content":
                      "<retrieval_status>success</retrieval_status>\n<task_id>b1</task_id>\n"
                      "<status>completed</status>"}], 30)
        records = [user("go", 70), launched("b1", 60), read, assistant("read it", minutes_ago=29)]
        self.assertEqual(self.verdict(records), ("finished", ""))
        restart = notice("b1", 1, "stopped")
        self.assertEqual(self.verdict(records + [restart]), ("finished", ""))

    def test_monitors(self):
        started = launched("m1", 60, "taskId")
        watching = [user("go", 70), started, monitor_event("m1", 30),
                    assistant("still watching", minutes_ago=29)]
        self.assertEqual(self.verdict(watching), ("interrupted", agent_sessions.KILLED))
        self.assertEqual(self.verdict(watching + [notice("m1", 1, "stopped")]),
                         ("interrupted", agent_sessions.KILLED))
        self.assertEqual(self.verdict(watching + [notice("m1", 1, "stopped")], done=True),
                         ("finished", ""))
        for ending in ("[Monitor expired after 30m with 1 event delivered. Re-arm it.]",
                       "[Monitor timed out — re-arm if needed.]"):
            expired = user("<task-notification>\n<task-id>m1</task-id>\n<event>%s</event>\n"
                           "</task-notification>" % ending, 10)
            self.assertEqual(self.verdict(watching + [expired, assistant("ok", minutes_ago=9)]),
                             ("finished", ""), ending)

    def test_subagents_that_finished_at_once(self):
        done_at_once = user([{"type": "tool_result", "tool_use_id": "t", "content": "done"}], 60,
                            toolUseResult={"agentId": "a2", "status": "completed"})
        self.assertEqual(self.verdict([user("go", 70), done_at_once,
                                       assistant("ok", minutes_ago=59)]), ("finished", ""))

    def test_subagents(self):
        waiting = [user("go", 70), subagent("a1", 60), assistant("waiting", minutes_ago=59)]
        self.assertEqual(self.verdict(waiting)[0], "interrupted")
        reply = user('<agent-message from="a1">\ndone\n</agent-message>', 3)
        # A subagent's message to the session does not mean it has finished.
        self.assertEqual(self.verdict(waiting + [reply, assistant("thanks", minutes_ago=2)]),
                         ("interrupted", agent_sessions.KILLED))
        self.assertEqual(self.verdict(waiting + [reply, assistant("thanks", minutes_ago=2),
                                                 notice("a1", 1)]), ("finished", ""))

    def test_messages_absorbed_in_the_middle_of_a_turn(self):
        start = launched("b1", 60)
        records = [user("go", 70), start, absorbed(hand_back("b1"), 30),
                   absorbed(notice("b1"), 30), assistant("done", minutes_ago=29)]
        self.assertEqual(self.verdict(records), ("finished", ""))
        self.assertEqual(self.verdict(records + [notice("b1")]), ("finished", ""))
        queued = queue("enqueue", 1, notice("b1")["message"]["content"])
        self.assertEqual(self.verdict(records + [queued]), ("finished", ""))
        with_image = user([{"type": "image"}, {"type": "text", "text": hand_back("b1")[
            "message"]["content"]}], 30)
        image_only = records[:2] + [absorbed(with_image, 30), records[4], notice("b1", 1)]
        self.assertEqual(self.verdict(image_only), ("finished", ""))
        self.assertEqual(self.verdict(records[:2] + records[4:])[0], "interrupted")

    def test_one_notice_for_several_tasks(self):
        both = user("<task-notification>\n<task-id>b1</task-id>\n<task-id>b2</task-id>\n"
                    "<status>stopped</status>\n</task-notification>", 10)
        records = [user("go", 70), launched("b1", 60), launched("b2", 59), both,
                   assistant("restarting both", minutes_ago=9)]
        self.assertEqual(self.verdict(records), ("finished", ""))
        started = launched("m1", 58, "taskId")
        mixed = user(message_of(notice("b1", 10)) + "\n" + message_of(monitor_event("m1", 10)),
                     10)
        self.assertEqual(self.verdict([user("go", 70), launched("b1", 60), started, mixed,
                                       assistant("noted", minutes_ago=9)]),
                         ("interrupted", agent_sessions.KILLED))

    def test_local_commands(self):
        model = [user("<command-name>/model</command-name>", 2),
                 user("<local-command-stdout>Set model</local-command-stdout>", 2)]
        self.assertEqual(self.verdict(FINISHED + model), ("finished", ""))
        self.assertEqual(self.verdict(FINISHED + [user("<command-name>/ship</command-name>")]),
                         ("interrupted", "it never replied to its last message"))

    def test_messages_that_expect_no_reply(self):
        for text in ("<bash-input>ls</bash-input>", "<bash-stdout>a</bash-stdout>",
                     "<local-command-stdout>Set model</local-command-stdout>",
                     "<system-reminder>\nThe session's working directory has changed to "
                     "/x.\n</system-reminder>",
                     "<system-reminder>\n<tools-used-before-summary>SubagentHandback"
                     "</tools-used-before-summary>\n</system-reminder>\n",
                     "<system-reminder>\nThe session's working directory has changed to /x."
                     "\n</system-reminder>\nCodebase and user instructions are shown below."):
            self.assertEqual(self.verdict(FINISHED + [user(text)]), ("finished", ""), text)
        for text in ("<system-reminder>x</system-reminder>\nAnd now, a question?",
                     "<system-reminder>a</system-reminder>\nPlease fix X\n"
                     "<system-reminder>b</system-reminder>",
                     "Stop hook feedback:\nUpdate your session title"):
            self.assertEqual(self.verdict(FINISHED + [user(text)])[0], "interrupted", text)

    def test_nothing_to_go_on(self):
        self.assertEqual(self.verdict([]), ("unknown", "its transcript ends with no messages"))
        self.assertEqual(self.verdict([user("<bash-input>ls</bash-input>")]),
                         ("unknown", "its transcript ends with no messages"))


class Wake(unittest.TestCase):
    DEFAULT = {
        ("wake", IDS["limit"], "an API error: You've hit your limit"),
        ("unknown", IDS["no-transcript"], "it has no transcript"),
        ("unknown", IDS["empty"], "its transcript has no messages"),
        ("reorient", IDS["stopped-long-ago"], ""),
        ("wake", IDS["unanswered"], "it never replied to its last message"),
        ("wake", IDS["watching-killed"], agent_sessions.KILLED),
        ("wake", IDS["old-launch"], agent_sessions.KILLED),
        ("wake", IDS["old-subagent"], agent_sessions.KILLED),
        ("reorient", IDS["unguarded"], ""),
        ("unreachable", IDS["moved"],
         "its folder %s no longer exists" % os.path.join(HOME, "dev", "gone")),
        ("reorient", "1a2b3c4d-codex", ""),
        ("wake", "codex-quit-a", "Codex quit during its turn"),
        ("wake", "codex-quit-b", "Codex quit during its turn"),
    }
    CODEX = {("reorient", "1a2b3c4d-codex", ""),
             ("wake", "codex-quit-a", "Codex quit during its turn"),
             ("wake", "codex-quit-b", "Codex quit during its turn")}

    def rows(self, *argv):
        rows, code = run("wake", *argv)
        self.assertEqual(code, 0)
        return {(row["action"], row["id"], row["why"]) for row in rows}

    def test_sessions_to_wake_and_reorient(self):
        self.assertEqual(self.rows(), self.DEFAULT)
        self.assertIn('reorient    "contraptions: ✅ Finished tool" (claude-desktop %s) in auto '
                      'mode\n' % IDS["unguarded"], text("wake"))
        self.assertIn('reorient    "🐤 Unrelated thread" (codex 1a2b3c4d-codex)\n', text("wake"))

    def test_harness(self):
        self.assertEqual(self.rows("--harness", "codex"), self.CODEX)
        self.assertEqual(self.rows("--harness", "claude"), self.DEFAULT - self.CODEX)

    def test_idle_time(self):
        self.assertEqual(self.rows("--harness", "codex", "--idle", "0.5"),
                         self.CODEX | {("reorient", "codex-open", "")})
        self.assertEqual(self.rows("--idle", "14"),
                         {row for row in self.DEFAULT if row[0] != "reorient"})

    def test_states(self):
        paused = {("reorient", IDS["dormant"], ""), ("reorient", "codex-paused", "")}
        remote = {("reorient", "codex-remote", "")}
        skipped = paused | remote
        self.assertEqual(self.rows("--skip-state"), self.DEFAULT | skipped)
        self.assertEqual(self.rows("--skip-state", "⏸️"), self.DEFAULT | remote)
        self.assertEqual(self.rows("--state", "⏸️", "🛰️", "--skip-state"), skipped)
        self.assertEqual(self.rows("--state", "⏸️"), paused)
        self.assertEqual(self.rows("--state", "\u23f8"), paused)
        self.assertEqual(self.rows("--state", "🛰️"), remote)
        self.assertEqual(self.rows("--state", "⏸️", "✅"),
                         paused | {("reorient", IDS["unguarded"], "")})
        self.assertEqual(self.rows("--skip-state", "🧱"),
                         {row for row in self.DEFAULT | skipped
                          if row[1] in ("1a2b3c4d-codex", IDS["unguarded"],
                                        IDS["watching-killed"])} | skipped)
        self.assertEqual(self.rows("--skip-state", "🧱", "--skip-state", "⏸️"),
                         self.rows("--skip-state", "🧱", "⏸️"))
        self.assertEqual(self.rows("--state", "🐤", "--state", "✅"),
                         {("reorient", "1a2b3c4d-codex", ""), ("reorient", IDS["unguarded"], "")})

    def test_sender_mode(self):
        # Every Claude session here is in auto mode but the paused one, which
        # is in bypassPermissions mode; Codex threads have no mode.
        def marked(*argv):
            rows, code = run("wake", "--skip-state", *argv)
            self.assertEqual(code, 0)
            return {row["id"]: row["lowerTo"] for row in rows if row["lowerTo"]}
        claude = {row[1] for row in self.DEFAULT - self.CODEX} | {IDS["dormant"]}
        self.assertEqual(marked(), {})
        self.assertEqual(marked("--sender-mode", "bypassPermissions"), {})
        self.assertEqual(marked("--sender-mode", "auto"), {IDS["dormant"]: "auto"})
        self.assertEqual(marked("--sender-mode", "plan"), dict.fromkeys(claude, "plan"))
        lines = text("wake", "--skip-state", "--sender-mode", "auto")
        self.assertIn('reorient    "VA, V5: ⏸️ Paused work" (claude-desktop %s) in '
                      'bypassPermissions mode (lower it to auto first)\n' % IDS["dormant"], lines)
        self.assertIn('reorient    "contraptions: ✅ Finished tool" (claude-desktop %s) in auto '
                      'mode\n' % IDS["unguarded"], lines)
        _, err, code = invoke("wake", "--sender-mode", "root")
        self.assertEqual(code, 2)
        self.assertIn("invalid choice: 'root'", err)

    def test_codex_turns(self):
        def verdict(ending, running, minutes=10):
            path = rollout("probe", ending, minutes / 60)
            session = agent_sessions.Session("codex", "probe", "🧱 Probe", HOME,
                                             thread={"rollout_path": path})
            return agent_sessions.codex_turn(session, lambda: running)
        long_ago, just_now = NOW - datetime.timedelta(days=1), NOW
        self.assertEqual(verdict("task_complete", None), ("finished", ""))
        self.assertEqual(verdict("turn_aborted", None), ("stopped", ""))
        unfinished = ("interrupted", "its turn never ended")
        self.assertEqual(verdict("task_started", None), unfinished)
        self.assertEqual(verdict("task_started", just_now), unfinished)
        self.assertEqual(verdict("task_started", long_ago), ("working", ""))
        session = agent_sessions.Session("codex", "probe", "🧱 Probe", HOME, thread={})
        self.assertEqual(agent_sessions.codex_turn(session), ("unknown", "it has no transcript"))
        oldest = agent_sessions.codex_started()
        self.assertIsNotNone(oldest)
        self.assertLessEqual(oldest, datetime.datetime.now(datetime.timezone.utc))

    def test_nothing_to_do(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            agent_sessions.command_wake(argparse.Namespace(
                json=False, harness=None, skip_state=None, state=None, idle=12), [])
        self.assertEqual(out.getvalue(), "no session needs waking or reorienting\n")


class Search(unittest.TestCase):
    def test_messages_only(self):
        rows, code = run("search", "zebra")
        self.assertEqual(code, 0)
        # Codex's agent messages, and archived sessions, are searched; hook
        # feedback, notifications, reminders and summaries are not.
        self.assertEqual([(row["harness"], row["id"], row["messages"]) for row in rows],
                         [("claude-desktop", IDS["zebra"], 2), ("codex", "codex-open", 1),
                          ("codex", "1a2b3c4d-codex", 1), ("codex", "codex-archived", 1)])
        self.assertIn("found the Zebra in the stable", rows[0]["context"])
        self.assertEqual([row["id"] for row in run("search", "zebra", "--harness", "codex")[0]],
                         ["codex-open", "1a2b3c4d-codex", "codex-archived"])
        for harness in ("claude", "claude-desktop"):
            self.assertEqual([row["id"] for row in run("search", "zebra", "--harness", harness)[0]],
                             [IDS["zebra"]], harness)
        self.assertEqual(run("search", "zebra", "--harness", "claude-cli")[0], [])
        self.assertEqual(run("search", "subagent saw")[0], [])
        self.assertEqual(run("search", "zebra.txt")[0], [])

    def test_text_that_json_escapes(self):
        # Transcripts are JSON, which escapes quotation marks, backslashes and
        # control characters, and a message is only part of its line.
        for regex in ('said "stripes"', r'"stripes"\s+then\nleft', '^find the zebra',
                      'in the stable$', r'\bkeeper\b', r'said .stripes.\sthen', '[" ]stripes'):
            self.assertEqual([row["id"] for row in run("search", regex)[0]], [IDS["zebra"]],
                             regex)
        self.assertEqual(run("search", "^the stable")[0], [])

    def test_text_and_limit(self):
        out = text("search", "zebra", "--limit", "1")
        self.assertRegex(out, r'^\d{4}-\d\d-\d\dT\d\d:\d\dZ  dormant "🧱 Zebra hunt" \(claude-desktop '
                              r'%s\), 2 messages: .*Zebra in the stable\n'
                              r'and 3 more sessions; --limit 0 lists them all\n$' % IDS["zebra"])
        self.assertEqual(text("search", "no such words"), "no session's messages match\n")
        self.assertIn("is not a regular expression", invoke("search", "(")[1])
        self.assertEqual(invoke("search", "(")[2], 2)
        # Python reads lookahead; ripgrep does not.
        self.assertIn("ripgrep failed", run("search", "zebra(?= please)")[1])

    def test_messages_across_restarts_and_in_the_middle_of_a_turn(self):
        def found(regex):
            return [(row["id"], row["messages"]) for row in run("search", regex)[0]]
        # The newer transcript repeats this message; it counts once.
        self.assertEqual(found("mapping the giraffes"), [(IDS["talker"], 1)])
        # Only the older transcript has this one.
        self.assertEqual(found("a word about giraffes"), [(IDS["talker"], 1)])
        # A person typed this while the session was working.
        self.assertEqual(found("giraffe calves"), [(IDS["talker"], 1)])
        # Other sessions' messages, what the agent sent them, the briefs it
        # gave new sessions, and system reminders are not searched.
        self.assertEqual(found("asking around"), [(IDS["talker"], 1)])
        for regex in ("only okapis", "in the east", "mapping giraffes too", "Mend the fence",
                      "reminder about giraffes", "in the north", "counting okapis",
                      "review the giraffe PR", "fence is down", "who holds VB", "fence status",
                      "count with me", "copied from the parent", "of two", "duck reports",
                      "parrot reports", "quack louder", "lost in the post", "never arrived"):
            self.assertEqual(found(regex), [], regex)


class Transcript(unittest.TestCase):
    TALKER = [
        ("user", None, "first, a word about giraffes"),
        ("user", None, "please map the giraffes"),
        ("agent", None, "mapping the giraffes"),
        ("sent", IDS["vb"], "are you mapping giraffes too?"),
        ("received", IDS["vb"], "no, only okapis"),
        ("received", "send-pr", "review the giraffe PR"),
        ("received", IDS["va"], "the fence is down"),
        ("received", "uds:/tmp/cc-socks/5.sock", "who holds VB?"),
        ("agent", None, "asking around"),
        ("sent", "uds:/tmp/cc-socks/2.sock", "fence status?"),
        ("sent", "VG: 🧱 Terminal two", "count with me"),
        ("started", None, "task_1cee9098"),
        ("received", IDS["vb"], "first of two"),
        ("received", IDS["va"], "second of two"),
        ("agent", None, "calling the duck"),
        ("received", None, "from nobody"),
        ("user", None, "also count the giraffe calves"),
        ("received", IDS["vb"], "the calves are in the east"),
        ("agent", None, "starting a counter"),
        ("started", None, "VG: 🧱 Count giraffe calves\n\nCount the calves."),
        ("proposed", None, "🐞 Mend the fence\n\nMend the fence."),
        ("agent", None, "the giraffes are mapped")]

    def messages(self, *argv):
        """The messages of the one session a command line picks out."""
        [row], code = run("transcript", *argv)
        self.assertEqual(code, 0)
        return [(m["kind"], m["session"], m["text"]) for m in row["messages"]]

    def test_claude_desktop_session_across_restarts(self):
        # Each record counts once, though the newer transcript repeats the
        # older one; subagents' messages, messages to subagents, tool calls
        # and results, notifications, shell commands and reminders are left
        # out.
        self.assertEqual(self.messages("--session", IDS["talker"]), self.TALKER)
        [row], _ = run("transcript", "--session", IDS["talker"])
        self.assertEqual((row["harness"], row["id"], row["title"]),
                         ("claude-desktop", IDS["talker"], "🧱 Talks to sessions"))
        times = [m["time"] for m in row["messages"]]
        self.assertEqual((times, times[0]), (sorted(times), stamp(61)))
        # Any of the session's IDs names it.
        self.assertEqual(self.messages("--session", uuid(3055)), self.TALKER)

    def test_claude_cli_session(self):
        self.assertEqual(self.messages("--session", IDS["terminal-1"]),
                         [("user", None, "do it"), ("agent", None, "done")])

    def test_codex_thread(self):
        # The message Codex records twice counts once; other tool calls are
        # left out.
        self.assertEqual(self.messages("--session", "codex-talks", "--include-archived"), [
            ("user", None, "count the okapis"),
            ("sent", uuid(78), "are you counting okapis?"),
            ("received", uuid(77), "yes, in the north"),
            ("agent", None, "the okapis are counted")])

    def test_since_last_and_width(self):
        later = self.TALKER[self.TALKER.index(("user", None, "also count the giraffe calves")):]
        for since in (stamp(40), stamp(40).removesuffix("Z"),
                      (NOW - datetime.timedelta(minutes=40)).astimezone(
                          datetime.timezone(datetime.timedelta(hours=-8))).isoformat()):
            self.assertEqual(self.messages("--session", IDS["talker"], "--since", since),
                             later, since)
        self.assertEqual(self.messages("--session", IDS["talker"], "--last", "2"),
                         self.TALKER[-2:])
        self.assertEqual(self.messages("--session", IDS["talker"], "--since", stamp(60),
                                       "--last", str(len(self.TALKER))), self.TALKER[1:])
        self.assertEqual(self.messages("--session", IDS["talker"], "--last", "1",
                                       "--width", "13"), [("agent", None, "the giraffes…")])
        self.assertEqual(self.messages("--session", IDS["talker"], "--last", "1",
                                       "--width", "100"), self.TALKER[-1:])
        self.assertEqual(self.messages("--session", IDS["talker"], "--since", stamp(-1)), [])
        for option, value, complaint in (
                ("--since", "yesterday", "'yesterday' is not an ISO 8601 date or time"),
                ("--last", "0", "'0' is not a whole number above 0"),
                ("--last", "-3", "'-3' is not a whole number above 0"),
                ("--width", "wide", "'wide' is not a whole number above 0")):
            _, err, code = invoke("transcript", "--session", IDS["talker"], option, value)
            self.assertEqual(code, 2, value)
            self.assertIn(complaint, err)

    def test_text(self):
        out = text("transcript", "--session", IDS["talker"], "--since", stamp(39),
                   "--width", "50")
        vb = '"VB: 🟠 #10235 Highlight Jinja templates" (claude-desktop %s)' % IDS["vb"]
        self.assertEqual(out, '"🧱 Talks to sessions" (claude-desktop %s)\n\n' % IDS["talker"]
                         + "".join("%sZ %s:\n%s\n\n" % (stamp(minutes)[:16], who, body)
                                   for minutes, who, body in [
            (39, "from " + vb, "  the calves are in the east"),
            (38, "agent", "  starting a counter"),
            (38, "agent started a session",
             "  VG: 🧱 Count giraffe calves\n\n  Count the calves."),
            (38, "agent proposed a session", "  🐞 Mend the fence\n\n  Mend the fence."),
            (35, "agent", "  the giraffes are mapped")]))
        everything = text("transcript", "--session", IDS["talker"])
        self.assertIn("agent to %s:\n  are you mapping giraffes too?\n" % vb, everything)
        self.assertIn('from "VA: 📚 (VB) Terraform templates in cf view" (claude-desktop %s):\n'
                      "  the fence is down\n" % IDS["va"], everything)
        self.assertIn("from send-pr:\n  review the giraffe PR\n", everything)
        self.assertIn("from a session that the transcript does not name:\n  from nobody\n",
                      everything)
        self.assertIn("agent to uds:/tmp/cc-socks/2.sock:\n  fence status?\n", everything)
        # A session this tool does not know is named by its ID.
        self.assertIn("agent to %s:\n" % uuid(78), text("transcript", "--session", "codex-talks",
                                                        "--include-archived"))
        self.assertEqual(text("transcript", "--session", IDS["archived"], "--include-archived"),
                         '"ℂFG, 𝛌Q1: 📚 Old scheduler work" (claude-desktop %s)\n\n'
                         "no transcript\n\n" % IDS["archived"])
        self.assertEqual(text("transcript", "--session", IDS["empty"]),
                         '"🧱 Empty transcript" (claude-desktop %s)\n\nno messages\n\n'
                         % IDS["empty"])

    def test_compressed_and_deleted_transcripts(self):
        self.assertEqual(self.messages("--session", "codex-zipped", "--include-archived"),
                         [("user", None, "a zipped okapi"), ("agent", None, "done")])
        [row], _ = run("show", "--session", "codex-zipped", "--include-archived")
        zipped = os.path.join(HOME, ".codex", "sessions", "codex-zipped.jsonl.zst")
        self.assertEqual((row["transcripts"], row["lastTurn"]), ([zipped], "finished"))
        self.assertEqual([r["id"] for r in run("search", "zipped okapi")[0]], ["codex-zipped"])
        self.assertEqual(self.messages("--session", "codex-lost", "--include-archived"), [])
        [row], _ = run("show", "--session", "codex-lost", "--include-archived")
        self.assertEqual((row["transcripts"], row["lastTurn"]), ([], "unknown"))
        self.assertEqual(text("transcript", "--session", "codex-lost", "--include-archived"),
                         '"🪻 Lost its transcript" (codex codex-lost)\n\nno transcript\n\n')

    def test_search_needs_zstd_only_for_compressed_transcripts(self):
        # A PATH with ripgrep but not zstd.
        tools = tempfile.mkdtemp(dir=HOME)
        os.symlink(shutil.which("rg"), os.path.join(tools, "rg"))
        with unittest.mock.patch.dict(os.environ, {"PATH": tools}):
            self.assertEqual(run("search", "zipped okapi")[1], "agent-sessions: search needs the "
                             "zstd command to read the transcripts that Codex compressed")
            self.assertEqual(run("search", "giraffe calves", "--harness", "claude")[0][0]["id"],
                             IDS["talker"])

    def test_names_and_all_pick_sessions_as_show_does(self):
        def picked(*argv, command="transcript"):
            rows, code = run(command, *argv)
            return [row["id"] for row in rows], code
        for argv in (("--session", "codex-talks"), ("--worktree", "VB", "--session", IDS["va"]),
                     ("--worktree", "VB", "--harness", "codex"), ("--all", "--grep", "talk"),
                     ("--all", "--include-archived", "--grep", "talk"),
                     ("--all", "--state", "🪻", "--include-archived", "--harness", "codex")):
            self.assertEqual(picked(*argv), picked(*argv, command="show"), argv)
        self.assertEqual(picked("--all", "--include-archived", "--grep", "talk"),
                         ([IDS["talker"], "codex-talks"], 0))
        # The sessions come in the order list prints them.
        self.assertEqual(picked("--worktree", "VB")[0], [IDS["va"], IDS["vb"]])
        self.assertEqual(invoke("transcript", "--session", "no-such-session")[2],
                         "agent-sessions: no session matches --session no-such-session; "
                         "--include-archived includes archived sessions; --include-untitled "
                         "includes untitled Codex threads")
        for argv in ((), ("--all", "--session", IDS["talker"])):
            self.assertIn("transcript needs either --all or at least one of --session, "
                          "--worktree", invoke("transcript", *argv)[1])


class Graph(unittest.TestCase):
    def test_edges(self):
        edges = {(row["session"]["id"], row["base"]): row for row in run("graph")[0]}
        self.assertEqual(set(edges), {(IDS["va"], "VB"), (IDS["stacked-dangling"], "ℂFG"),
                                      (IDS["stacked-dangling"], "ℂEG"), (IDS["waiting"], "VC"),
                                      (IDS["stacked-two"], "EQ"), (IDS["stacked-two"], "V5"),
                                      (IDS["stacked-main"], "cfs"),
                                      (IDS["stacked-main"], "fbrc.social")})
        self.assertEqual(edges[(IDS["stacked-two"], "V5")]["dormantClaims"], [ref(IDS["dormant"])])
        self.assertEqual(edges[(IDS["va"], "VB")]["heldBy"], [ref(IDS["vb"])])
        self.assertEqual(edges[(IDS["va"], "VB")]["session"], ref(IDS["va"]))
        self.assertEqual(edges[(IDS["stacked-dangling"], "ℂFG")]["heldBy"], [])
        self.assertFalse(edges[(IDS["stacked-dangling"], "ℂFG")]["exists"])

    def test_text_and_mermaid(self):
        lines = text("graph").splitlines()
        self.assertIn("  on ℂFG: no session claims it; it does not exist", lines)
        mermaid = text("graph", "--mermaid")
        self.assertTrue(mermaid.startswith("graph LR\n"))
        self.assertIn("-->|VB|", mermaid)
        self.assertIn('["ℂFG (no holder)"]', mermaid)
        self.assertIn('["VA, V5: ⏸️ Paused work (no running process)"]', mermaid)
        start = lines.index(agent_sessions.Session(
            "claude", IDS["stacked-two"], "VH: 📚 (EQ, V5) Waits on EQ", "").label())
        self.assertEqual([line.split(":")[0] for line in lines[start + 1:start + 3]],
                         ["  on EQ", "  on V5"])
        _, err, code = invoke("graph", "--mermaid", "--json")
        self.assertEqual(code, 2)
        self.assertIn("--mermaid and --json cannot be used together", err)


class MessageModeGate(unittest.TestCase):
    def test_the_hook_that_reads_modes_through_this_tool_passes_its_cases(self):
        finished = subprocess.run([sys.executable, MESSAGE_GATE_CASES],
                                  capture_output=True, text=True)
        self.assertEqual(finished.returncode, 0, finished.stdout + finished.stderr)


class Antigravity(unittest.TestCase):
    def test_conversations_transcripts_search_and_free_ranges(self):
        with tempfile.TemporaryDirectory() as home:
            gate_dst = os.path.join(home, ".claude", "hooks", "spawn-task-gate.py")
            os.makedirs(os.path.dirname(gate_dst), exist_ok=True)
            shutil.copy2(REAL_GATE, gate_dst)

            labs = os.path.join(home, "dev", "commonfabric", "labs")
            root = os.path.join(labs, "root")
            os.makedirs(root)
            subprocess.run(["git", "-C", root, "init", "-q", "-b", "main"], check=True)
            subprocess.run(["git", "-C", root, "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", root, "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", root, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
            subprocess.run(["git", "-C", root, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
            for code in ("01", "11", "A1", "W1", "W2"):
                subprocess.run(["git", "-C", root, "worktree", "add", "-q", "--detach",
                                os.path.join(labs, code), "HEAD"], check=True)

            agy = os.path.join(home, ".gemini", "antigravity")
            os.makedirs(agy)
            db_path = os.path.join(agy, "conversation_summaries.db")
            with sqlite3.connect(db_path) as db:
                db.execute(
                    "CREATE TABLE conversation_summaries ("
                    "conversation_id TEXT PRIMARY KEY, title TEXT, preview TEXT, "
                    "workspace_uris TEXT, status TEXT, parent_conversation_id TEXT, "
                    "nesting_depth INTEGER, not_fully_idle INTEGER, killed INTEGER, "
                    "last_modified_time TEXT)"
                )
                db.execute(
                    "CREATE TABLE conversations_fts (conversation_id TEXT, archived INTEGER)"
                )
                recent = stamp(5)
                db.executemany(
                    "INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        ("agy-1", "W1: 🧱 Neon work", "Neon preview",
                         json.dumps(["file://" + os.path.join(labs, "W1")]),
                         "CASCADE_RUN_STATUS_IDLE", "", 0, 0, 0, recent),
                        ("agy-peer", "💬 Peer session", "Peer preview", "[]",
                         "CASCADE_RUN_STATUS_IDLE", "", 0, 0, 0,
                         "2020-01-01T00:00:00Z"),
                        ("agy-interrupted", "W3: 🧱 Cut off", "", "[]",
                         "CASCADE_RUN_STATUS_IDLE", "", 0, 0, 0, recent),
                        ("agy-peer-unanswered", "W5: 💬 Peer woke me", "", "[]",
                         "CASCADE_RUN_STATUS_IDLE", "", 0, 0, 0, recent),
                        ("agy-running", "W4: 🧱 Running", "", "[]",
                         "CASCADE_RUN_STATUS_RUNNING", "", 0, 0, 0, recent),
                        ("agy-sub", "W2: 🧱 Subagent", "", "[]",
                         "CASCADE_RUN_STATUS_IDLE", "agy-1", 1, 0, 0, recent),
                        ("agy-arch", "W2: 🪻 Archived", "", "[]",
                         "CASCADE_RUN_STATUS_IDLE", "", 0, 0, 0, recent),
                    ],
                )
                db.executemany(
                    "INSERT INTO conversations_fts VALUES (?, ?)",
                    [
                        ("agy-1", 0), ("agy-peer", 0), ("agy-interrupted", 0),
                        ("agy-peer-unanswered", 0), ("agy-running", 0), ("agy-arch", 1),
                    ],
                )

            def write_transcript(cid, records):
                path = os.path.join(agy, "brain", cid, ".system_generated", "logs", "transcript.jsonl")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as handle:
                    for rec in records:
                        handle.write(json.dumps(rec) + "\n")

            write_transcript("agy-1", [
                {
                    "step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT",
                    "status": "DONE", "created_at": "2026-12-14T20:00:00Z",
                    "content": "<USER_REQUEST>\ninspect the platypus\n</USER_REQUEST>",
                },
                {
                    "step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE",
                    "status": "DONE", "created_at": "2026-12-14T20:00:10Z",
                    "model": "gemini-4-hydrogen-tiered-high",
                    "tool_calls": [
                        {
                            "name": "run_command",
                            "args": {
                                "CommandLine": json.dumps(
                                    'cat <<\'EOF\' > /tmp/b.txt\ndon\'t panic\nEOF\n'
                                    'FOO=1 ~/bin/antigravity-session start --title="🍄 Spawned child" '
                                    '--prompt="check the otter"; '
                                    '/usr/local/bin/antigravity-session start --title "🐝 Second" '
                                    '--prompt-file=/tmp/b.txt && '
                                    'echo ~/bin/antigravity-session start --title "Ignored echo" --prompt "no"\n'
                                    '~/bin/antigravity-session title "not a start"\n'
                                    '~/bin/antigravity-session start --title "unterminated'
                                ),
                            },
                        },
                    ],
                },
                {
                    "step_index": 2, "source": "MODEL", "type": "GENERIC",
                    "status": "DONE", "created_at": "2026-12-14T20:00:11Z",
                    "content": "Command exited with code 0.\n\nCommand output:\nchild-1\t🍄 Spawned child\n",
                },
                {
                    "step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE",
                    "status": "DONE", "created_at": "2026-12-14T20:00:15Z",
                    "model": "gemini-4-neon-high",
                    "tool_calls": [
                        {
                            "name": "run_command",
                            "args": {
                                "CommandLine": json.dumps(
                                    '~/bin/antigravity-session start --title "🍄 Failed child" --prompt "nope"'
                                ),
                            },
                        },
                    ],
                },
                {
                    "step_index": 4, "source": "MODEL", "type": "GENERIC",
                    "status": "DONE", "created_at": "2026-12-14T20:00:16Z",
                    "content": "Command exited with code 127.\n",
                },
                {
                    "step_index": 5, "source": "MODEL", "type": "GENERIC",
                    "status": "DONE", "created_at": "2026-12-14T20:00:20Z",
                    "content": 'Created the following subagent:\n{\n  "conversationId":  "sub-abc"\n}',
                },
                {
                    "step_index": 6, "source": "MODEL", "type": "PLANNER_RESPONSE",
                    "status": "DONE", "created_at": "2026-12-14T20:00:25Z",
                    "model": "gemini-4-neon-high",
                    "tool_calls": [
                        {
                            "name": "send_message",
                            "args": {
                                "Recipient": json.dumps("agy-peer"),
                                "Message": '"say \\"banana\\" \\u2705 secret-peer-token\\u26',
                            },
                        },
                        {
                            "name": "send_message",
                            "args": {
                                "Recipient": json.dumps("sub-abc"),
                                "Message": json.dumps("subagent follow-up"),
                            },
                        },
                        {
                            "name": "send_message",
                            "args": {
                                "Recipient": json.dumps("agy-1/task-9"),
                                "Message": json.dumps("task recipient ignored"),
                            },
                        },
                    ],
                },
                {
                    "step_index": 7, "source": "MODEL", "type": "PLANNER_RESPONSE",
                    "status": "DONE", "created_at": "2026-12-14T20:00:27Z",
                    "model": "gemini-4-neon-high",
                    "tool_calls": [
                        {
                            "name": "send_message",
                            "args": {
                                "Recipient": json.dumps("agy-peer"),
                                "Message": json.dumps("failed peer message"),
                            },
                        },
                    ],
                },
                {
                    "step_index": 8, "source": "MODEL", "type": "GENERIC",
                    "status": "ERROR", "created_at": "2026-12-14T20:00:28Z",
                    "content": "delivery failed",
                },
                {
                    "step_index": 9, "source": "SYSTEM", "type": "SYSTEM_MESSAGE",
                    "status": "DONE", "created_at": "2026-12-14T20:00:30Z",
                    "content": (
                        "<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-14T20:00:30Z "
                        "sender=agy-peer priority=MESSAGE_PRIORITY_HIGH "
                        "content=peer says raspberry secret-recv-token\n</SYSTEM_MESSAGE>"
                        "\n<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-14T20:00:30Z "
                        "sender=agy-peer priority=MESSAGE_PRIORITY_HIGH "
                        "content=second peer block\n</SYSTEM_MESSAGE>"
                    ),
                },
                {
                    "step_index": 10, "source": "SYSTEM", "type": "SYSTEM_MESSAGE",
                    "status": "DONE", "created_at": "2026-12-14T20:00:31Z",
                    "content": (
                        "<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-14T20:00:31Z "
                        "sender=sub-abc priority=MESSAGE_PRIORITY_HIGH "
                        "content=subagent report\n</SYSTEM_MESSAGE>"
                    ),
                },
                {
                    "step_index": 11, "source": "SYSTEM", "type": "SYSTEM_MESSAGE",
                    "status": "DONE", "created_at": "2026-12-14T20:00:32Z",
                    "content": (
                        "<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-14T20:00:32Z "
                        "sender=agy-1/task-9 priority=MESSAGE_PRIORITY_HIGH "
                        "content=task done\n</SYSTEM_MESSAGE>"
                    ),
                },
                {
                    "step_index": 12, "source": "MODEL", "type": "PLANNER_RESPONSE",
                    "status": "DONE", "created_at": "2026-12-14T20:01:00Z",
                    "model": "gemini-4-neon-high",
                    "content": "the platypus is healthy",
                },
            ])
            write_transcript("agy-peer", [
                {
                    "step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT",
                    "status": "DONE", "created_at": "2020-01-01T00:00:00Z",
                    "content": "<USER_REQUEST>\nhello\n</USER_REQUEST>",
                },
                {
                    "step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE",
                    "status": "DONE", "created_at": "2020-01-01T00:00:10Z",
                    "model": "gemini-4-neon-high",
                    "content": "done",
                },
            ])
            write_transcript("agy-interrupted", [
                {
                    "step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT",
                    "status": "DONE", "created_at": recent,
                    "content": "<USER_REQUEST>\nkeep going\n</USER_REQUEST>",
                },
            ])
            write_transcript("agy-peer-unanswered", [
                {
                    "step_index": 0, "source": "MODEL", "type": "PLANNER_RESPONSE",
                    "status": "DONE", "created_at": recent,
                    "model": "gemini-4-neon-high",
                    "content": "earlier reply",
                },
                {
                    "step_index": 1, "source": "SYSTEM", "type": "SYSTEM_MESSAGE",
                    "status": "DONE", "created_at": recent,
                    "content": (
                        "<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-14T20:00:30Z "
                        "sender=agy-1 priority=MESSAGE_PRIORITY_HIGH "
                        "content=please respond\n</SYSTEM_MESSAGE>"
                    ),
                },
            ])

            ann_dir = os.path.join(agy, "annotations")
            os.makedirs(ann_dir, exist_ok=True)
            with open(os.path.join(ann_dir, "agy-peer.pbtxt"), "w", encoding="utf-8") as handle:
                handle.write('title:"W2: 🧱 Peer"  tags:"other"  tags:"spawned-by:agy-1"  conversation_group_id:"🧱"\n')
            with open(os.path.join(ann_dir, "agy-1.pbtxt"), "w", encoding="utf-8") as handle:
                handle.write('title:"W1: 🧱 tags:\\"spawned-by:fake\\""  tags:"unrelated"  tags:"spawned-by:"\n')

            env = {k: v for k, v in os.environ.items()
                   if k not in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "ANTIGRAVITY_APP_DATA_DIR")}
            env["HOME"] = home

            def call(*argv):
                res = subprocess.run([sys.executable, TOOL, "--json", *argv],
                                     capture_output=True, text=True, env=env)
                self.assertEqual(res.returncode, 0, res.stderr)
                return json.loads(res.stdout)

            listed = call("list", "--harness", "antigravity")
            by_id = {r["id"]: r for r in listed}
            self.assertEqual(
                set(by_id),
                {"agy-1", "agy-peer", "agy-interrupted", "agy-peer-unanswered", "agy-running"},
            )
            self.assertEqual(by_id["agy-1"]["worktrees"], ["W1"])
            self.assertEqual(by_id["agy-1"]["status"], "open")
            self.assertEqual(by_id["agy-1"]["model"], "gemini-4-neon-high")
            self.assertIsNone(by_id["agy-interrupted"]["model"])
            self.assertIsNone(by_id["agy-running"]["model"])

            shown = call("show", "--session", "agy-1")
            self.assertEqual(shown[0]["lastTurn"], "finished")
            self.assertEqual(shown[0]["model"], "gemini-4-neon-high")
            self.assertIsNone(shown[0]["spawnedFrom"])
            peers = {r["id"]: r for r in call("show", "--session", "agy-peer")}
            self.assertEqual(peers["agy-peer"]["spawnedFrom"], "agy-1")
            self.assertIsNone(peers["agy-peer-unanswered"]["spawnedFrom"])
            self.assertIsNone(call("show", "--session", "agy-running")[0]["spawnedFrom"])

            tr = call("transcript", "--session", "agy-1")
            self.assertEqual(
                [(m["kind"], m["session"], m["text"]) for m in tr[0]["messages"]],
                [
                    ("user", None, "inspect the platypus"),
                    ("started", None, "🍄 Spawned child\n\ncheck the otter"),
                    ("started", None, "🐝 Second\n\n(prompt file: /tmp/b.txt)"),
                    ("sent", "agy-peer", 'say "banana" ✅ secret-peer-token'),
                    ("received", "agy-peer", "peer says raspberry secret-recv-token"),
                    ("received", "agy-peer", "second peer block"),
                    ("agent", None, "the platypus is healthy"),
                ],
            )

            hits = call("search", "platypus", "--harness", "antigravity")
            self.assertEqual([h["id"] for h in hits], ["agy-1"])
            # Peer SYSTEM_MESSAGE and send_message are excluded from search
            self.assertEqual(call("search", "secret-peer-token", "--harness", "antigravity"), [])
            self.assertEqual(call("search", "secret-recv-token", "--harness", "antigravity"), [])

            woke = {r["id"]: r["action"] for r in call("wake", "--harness", "antigravity")}
            self.assertEqual(
                woke,
                {
                    "agy-interrupted": "wake",
                    "agy-peer-unanswered": "wake",
                    "agy-peer": "reorient",
                },
            )

            self.assertEqual([r["worktree"] for r in call("free", "labs", "--harness", "antigravity")], ["W2"])
            self.assertEqual([r["worktree"] for r in call("free", "labs", "--harness", "claude")], ["A1"])
            self.assertEqual([r["worktree"] for r in call("free", "labs", "--harness", "codex")], ["11"])
            self.assertEqual([r["worktree"] for r in call("free", "labs")], ["11", "A1", "W2"])
            self.assertEqual(call("free", "labs", "--prefix", "0"), [])

    def test_antigravity_spawned_from_annotations(self):
        with tempfile.TemporaryDirectory() as ann_dir:
            def write_pbtxt(cid, content):
                path = os.path.join(ann_dir, "%s.pbtxt" % cid)
                mode = "wb" if isinstance(content, bytes) else "w"
                kwargs = {} if isinstance(content, bytes) else {"encoding": "utf-8"}
                with open(path, mode, **kwargs) as handle:
                    handle.write(content)

            write_pbtxt("plain", 'title:"Test"  tags:"other"  tags:"spawned-by:parent-1"\n')
            write_pbtxt("list-syntax", 'tags: ["other", "spawned-by:parent-2"]\n')
            write_pbtxt("after-list", 'tags: ["other"]\ntags: "spawned-by:after-list"\n')
            write_pbtxt("adjacent-and-escaped", 'tags: "spawned-by:" \'parent\\0553\'\n')
            write_pbtxt(
                "all-escapes",
                'tags: "spawned-by:\\303" "\\251\\x2d\\X34\\u0035\\U00000036\\uD83E\\uDDF1\\uD800\\\\055"\n',
            )
            write_pbtxt("unterminated-prev", 'title: "unclosed\ntags: "spawned-by:next-line"\n')
            write_pbtxt(
                "ignored-constructs",
                '# tags: "spawned-by:comment"\n'
                'title: \'tags:"spawned-by:single-quoted"\'\n'
                'sub { tags: "spawned-by:nested-brace" }\n'
                'sub2 < tags: "spawned-by:nested-angle" >\n'
                'tags: "spawned-by:"\n'
                'tags: "spawned-by:   "\n'
                'tags: "spawned-by:parent-real"\n',
            )
            write_pbtxt("no-match", '# tags: "spawned-by:comment"\nsub { tags: "spawned-by:nested" }\n')
            write_pbtxt("bad-utf8", b'\xff\xfe')
            os.makedirs(os.path.join(ann_dir, "is-dir.pbtxt"))

            self.assertEqual(agent_sessions.antigravity_spawned_from("plain", ann_dir), "parent-1")
            self.assertEqual(agent_sessions.antigravity_spawned_from("list-syntax", ann_dir), "parent-2")
            self.assertEqual(agent_sessions.antigravity_spawned_from("after-list", ann_dir), "after-list")
            self.assertEqual(agent_sessions.antigravity_spawned_from("adjacent-and-escaped", ann_dir), "parent-3")
            self.assertEqual(
                agent_sessions.antigravity_spawned_from("all-escapes", ann_dir),
                "é-456🧱\ufffd\\055",
            )
            self.assertEqual(agent_sessions.antigravity_spawned_from("unterminated-prev", ann_dir), "next-line")
            self.assertEqual(agent_sessions.antigravity_spawned_from("ignored-constructs", ann_dir), "parent-real")
            self.assertIsNone(agent_sessions.antigravity_spawned_from("no-match", ann_dir))

            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                self.assertIsNone(agent_sessions.antigravity_spawned_from("missing", ann_dir))
            self.assertEqual(stderr.getvalue(), "")

            for bad in ("bad-utf8", "is-dir"):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    self.assertIsNone(agent_sessions.antigravity_spawned_from(bad, ann_dir))
                self.assertIn("agent-sessions: skipping", stderr.getvalue())

            with unittest.mock.patch.object(agent_sessions, "ANTIGRAVITY_ANNOTATIONS", ann_dir):
                from_db = agent_sessions.Session(
                    "antigravity", "plain", "🧱 Child", "",
                    conversation={"parent_conversation_id": "db-parent"},
                )
                from_tag = agent_sessions.Session(
                    "antigravity", "plain", "🧱 Child", "",
                    conversation={"parent_conversation_id": ""},
                )
                self.assertEqual(agent_sessions.describe(from_db, full=True)["spawnedFrom"], "db-parent")
                self.assertEqual(agent_sessions.describe(from_tag, full=True)["spawnedFrom"], "parent-1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
