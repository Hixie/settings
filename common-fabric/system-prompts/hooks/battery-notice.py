#!/usr/bin/env python3
"""Hook that tells each agent in a session when the computer runs on battery
power, and tells an agent that was told so when the computer is back on
wall power.

Supports both Claude Code (snake_case payloads on UserPromptSubmit,
PostToolUse, SessionStart, and Stop) and Antigravity (camelCase payloads on
PreInvocation and Stop).

github-hookbar, in the contraptions repository, runs this file with
"battery" or "wall" as its argument whenever the power source changes,
once the power.run setting in github-hookbar's configuration names it. Run
that way, on wall power, it wakes Claude sessions blocked in 🪫 via
send-claude-session and signals any running `battery-notice.py wait`
processes holding a lock for Antigravity conversations parked in 🪫.

In Antigravity, an agent parking in 🪫 starts `battery-notice.py wait` in
the background before ending its turn. That command sleeps via kqueue on
macOS's power-source notification (`com.apple.system.powersources.source`),
SIGUSR1 (for sleep/wake transitions reported by github-hookbar), and its
owner process's exit (so a server restart releases the lock) with zero
polling, clears the conversation's battery-notice state file when wall
power returns, prints the wall-power message, and exits so Antigravity wakes
the conversation automatically.

The hook asks IOKit how long the current power source will last. IOKit
answers kIOPSTimeRemainingUnlimited (-2) when the computer draws power from
a wall outlet, which includes a computer that has no battery. On battery it
answers an estimate in seconds, or -1 while it is still estimating.

Whether an agent has been told about the battery is kept in a file in the
session's own directory next to its transcript (or in
artifactDirectoryPath/scratch for Antigravity), so it is deleted along with
the session. The main conversation's file is named "battery-notice", and a
subagent's is named "battery-notice-AGENT_ID", so each agent is told on its
own. An agent with no file has not been told. The file is locked while it
is compared and recorded, so hooks for parallel tool calls, and the hook
and github-hookbar's run of it, report each change once.
"""

import ctypes
import fcntl
import functools
import glob
import importlib.util
import json
import os
import select
import signal
import struct
import subprocess
import sys

BATTERY = ("This computer is running on battery power. Avoid running "
           "extensive test runs or other CPU-intensive long-running tasks. "
           "A long command that has to run anyway can be run with "
           "`longrun.py run --freeze-on-battery`, which freezes it until "
           "wall power returns; while you wait for such a run, your state "
           "is 🔋. If you end your turn to wait for wall power instead, "
           "your state is 🪫, and a message will tell you when wall power "
           "returns.")
ANTIGRAVITY_BATTERY = (
    BATTERY + " Start `~/.gemini/hooks/battery-notice.py wait` in the "
    "background (`WaitMsBeforeAsync: 500`, plus `BypassSandbox: true` if "
    "`run_command` accepts it) before ending your turn in 🪫."
)
WALL = "We are now back on wall power. You may resume normal operations."
ANTIGRAVITY_NOT_WAITING = (
    "Your state is 🪫, but no `~/.gemini/hooks/battery-notice.py wait` "
    "command is running for this conversation, so nothing will wake you "
    "when wall power returns. Start `~/.gemini/hooks/battery-notice.py "
    "wait` in the background (`WaitMsBeforeAsync: 500`, plus `BypassSandbox: "
    "true` if `run_command` accepts it), then end your turn in 🪫."
)

TIME_REMAINING_UNLIMITED = -2.0
POWER_NOTIFICATION = b"com.apple.system.powersources.source"
ANTIGRAVITY_WAIT_LOCK = "battery-wait.lock"
# macOS struct flock: l_start (int64), l_len (int64), l_pid (int32),
# l_type (int16), l_whence (int16).
_FLOCK_FMT = "qqihh"
_WRLCK = struct.pack(_FLOCK_FMT, 0, 0, 0, fcntl.F_WRLCK, os.SEEK_SET)

CLAUDE_DIR = os.environ.get("CLAUDE_CONFIG_DIR",
                            os.path.expanduser("~/.claude"))
ANTIGRAVITY_BRAIN = os.path.join(
    os.environ.get("ANTIGRAVITY_APP_DATA_DIR")
    or os.path.expanduser("~/.gemini/antigravity"),
    "brain",
)
SEND_SESSION = os.path.expanduser("~/bin/send-claude-session")


def on_battery():
    iokit = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
    iokit.IOPSGetTimeRemainingEstimate.restype = ctypes.c_double
    return iokit.IOPSGetTimeRemainingEstimate() != TIME_REMAINING_UNLIMITED


def notice(transcript_path, battery, agent=None, forget=False, state_dir=None,
           battery_message=BATTERY):
    """Records whether the agent of the session whose transcript is
    TRANSCRIPT_PATH has been told that the computer is on battery, and
    returns what to tell it now, or None. AGENT is a subagent's ID, or None
    for the main conversation. FORGET treats the agent as told nothing."""
    session_dir = state_dir or os.path.splitext(transcript_path)[0]
    os.makedirs(session_dir, exist_ok=True)
    name = "battery-notice" if agent is None else "battery-notice-" + agent
    current = "battery" if battery else ""
    fd = os.open(os.path.join(session_dir, name), os.O_RDWR | os.O_CREAT, 0o600)
    with open(fd, "r+", encoding="utf-8") as told:
        fcntl.flock(told, fcntl.LOCK_EX)
        recorded = told.read()
        if recorded != current:
            told.seek(0)
            told.truncate()
            told.write(current)
    if forget:
        recorded = ""
    if recorded == current:
        return None
    return battery_message if battery else WALL


@functools.cache
def titles():
    """stop-title-state.py, the hook beside this one that reads session
    titles, footer lines, and session records."""
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)),
                        "stop-title-state.py")
    spec = importlib.util.spec_from_file_location("stop_title_state", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def waiter_pid(state_dir):
    """PID of a running `battery-notice.py wait` holding the POSIX lock in
    STATE_DIR, or None if no waiter is running."""
    try:
        with open(os.path.join(state_dir, ANTIGRAVITY_WAIT_LOCK), "rb") as handle:
            result = fcntl.fcntl(handle, fcntl.F_GETLK, _WRLCK)
    except OSError:
        return None
    _, _, pid, lock_type, _ = struct.unpack(_FLOCK_FMT, result)
    return pid if lock_type != fcntl.F_UNLCK and pid > 0 else None


def wake_blocked_sessions(claude_dir=CLAUDE_DIR, send_session=SEND_SESSION,
                          antigravity_brain=ANTIGRAVITY_BRAIN):
    """Sends the wall power notice, with the program SEND_SESSION, to each
    running Claude session that is idle with 🪫 in its title and was told
    about the battery, and signals every active `battery-notice.py wait`
    process under ANTIGRAVITY_BRAIN. Returns whether every Claude notice was
    sent."""
    sent = True
    for pid, record in titles().session_records(claude_dir):
        try:
            os.kill(int(pid), 0)
        except (ValueError, OSError):
            continue
        session = record.get("sessionId")
        if not session or record.get("status") != "idle" or not titles().title_has_state(
                record.get("name"), "🪫"):
            continue
        transcripts = glob.glob(os.path.join(claude_dir, "projects", "*",
                                             session + ".jsonl"))
        if len(transcripts) != 1 or not notice(transcripts[0], False):
            continue
        if subprocess.run([send_session, "battery-notice", session, WALL]).returncode:
            # The session was not told, so it is still owed the notice.
            notice(transcripts[0], True)
            sent = False
    for lock_path in glob.glob(os.path.join(antigravity_brain, "*", "scratch",
                                            ANTIGRAVITY_WAIT_LOCK)):
        pid = waiter_pid(os.path.dirname(lock_path))
        if pid:
            try:
                os.kill(pid, signal.SIGUSR1)
            except OSError:
                pass
    return sent


def antigravity_state_dir(payload):
    artifact_dir = payload.get("artifactDirectoryPath")
    if artifact_dir:
        return os.path.join(artifact_dir, "scratch")
    return os.path.splitext(payload["transcriptPath"])[0]


def owner_pid():
    """PID of the process that started this job (parent of the outermost
    process in our process group), or os.getppid() as fallback."""
    pgid = os.getpgrp()
    ppid = os.getppid()
    try:
        if ppid <= 1 or os.getpgid(ppid) != pgid:
            return ppid
    except ProcessLookupError:
        return 1
    try:
        out = subprocess.check_output(
            ["ps", "-eo", "pid=,ppid=,pgid="], text=True
        )
    except (OSError, subprocess.SubprocessError):
        return ppid
    parents = {}
    pgids = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 3:
            try:
                pid, p, g = int(parts[0]), int(parts[1]), int(parts[2])
            except ValueError:
                continue
            parents[pid] = p
            pgids[pid] = g
    pid = os.getpid()
    seen = {pid}
    parent = parents.get(pid, 0)
    while parent not in seen and pgids.get(parent) == pgid:
        seen.add(parent)
        pid = parent
        parent = parents.get(pid, 0)
    return parents.get(pid, ppid)


def wait_for_wall_power(state_dir=None, check_battery=on_battery,
                        notification=POWER_NOTIFICATION):
    """Block without polling until wall power returns, the owner process exits,
    or SIGTERM/SIGINT terminates the waiter, using kqueue on macOS's
    power-source notification and SIGUSR1 (sent by `battery-notice.py wall`
    after sleep/wake). Holds a POSIX write lock on STATE_DIR/battery-wait.lock
    while waiting. Returns 0 on wall power (after clearing battery-notice and
    printing WALL), 1 if the owner exits, or 128 + signal on SIGTERM/SIGINT."""
    if not state_dir:
        cid = os.environ.get("ANTIGRAVITY_CONVERSATION_ID")
        if not cid:
            sys.exit("battery-notice.py wait: ANTIGRAVITY_CONVERSATION_ID is "
                     "unset and --state-dir was not given")
        if os.path.basename(cid) != cid or cid in (".", ".."):
            sys.exit("battery-notice.py wait: invalid ANTIGRAVITY_CONVERSATION_ID: %r" % cid)
        state_dir = os.path.join(ANTIGRAVITY_BRAIN, cid, "scratch")

    owner = owner_pid()
    if owner <= 1:
        return 1

    libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    fd, token = ctypes.c_int(-1), ctypes.c_int()
    error = libc.notify_register_file_descriptor(
        notification, ctypes.byref(fd), 0, ctypes.byref(token))
    if error:
        sys.exit("battery-notice.py wait: notify_register_file_descriptor "
                 "failed: %d" % error)

    sigs = (signal.SIGUSR1, signal.SIGTERM, signal.SIGINT)
    prev = {}
    kq = None
    try:
        kq = select.kqueue()
        try:
            kq.control(
                [select.kevent(fd.value, select.KQ_FILTER_READ, select.KQ_EV_ADD),
                 select.kevent(owner, select.KQ_FILTER_PROC,
                               select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                               select.KQ_NOTE_EXIT)]
                + [select.kevent(s, select.KQ_FILTER_SIGNAL, select.KQ_EV_ADD)
                   for s in sigs],
                0,
            )
        except ProcessLookupError:
            return 1
        # Ignore signals before publishing our PID via F_SETLK so a concurrent
        # SIGUSR1 from wake_blocked_sessions() can never hit SIG_DFL.
        for s in sigs:
            prev[s] = signal.signal(s, signal.SIG_IGN)

        os.makedirs(state_dir, exist_ok=True)
        lock_fd = os.open(os.path.join(state_dir, ANTIGRAVITY_WAIT_LOCK),
                          os.O_RDWR | os.O_CREAT, 0o600)
        with open(lock_fd, "r+b") as lock:
            try:
                fcntl.fcntl(lock, fcntl.F_SETLK, _WRLCK)
            except (BlockingIOError, PermissionError):
                sys.exit("battery-notice.py wait: another waiter is already "
                         "running for %s" % state_dir)
            while check_battery():
                events = kq.control(None, 8)
                if any(ev.filter == select.KQ_FILTER_PROC for ev in events):
                    return 1
                for ev in events:
                    if ev.filter == select.KQ_FILTER_READ:
                        if not os.read(fd.value, 4096):
                            sys.exit("battery-notice.py wait: power notification stream closed")
                    elif ev.filter == select.KQ_FILTER_SIGNAL and ev.ident in (
                            signal.SIGTERM, signal.SIGINT):
                        return 128 + ev.ident
            notice("", False, state_dir=state_dir)
            print(WALL, flush=True)
            return 0
    finally:
        # Leave SIGUSR1 ignored if it was SIG_DFL so a late signal from a
        # concurrent wake_blocked_sessions() cannot kill the exiting process.
        for s, handler in prev.items():
            if s == signal.SIGUSR1 and handler == signal.SIG_DFL:
                continue
            signal.signal(s, handler)
        if kq is not None:
            kq.close()
        libc.notify_cancel(token)


def main(check_battery=on_battery):
    if sys.argv[1:] in (["battery"], ["wall"]):
        # The power source can switch again before this runs, so IOKit,
        # not the argument, says which it is.
        sys.exit(0 if check_battery() or wake_blocked_sessions() else 1)
    if sys.argv[1:] == ["wait"]:
        sys.exit(wait_for_wall_power(check_battery=check_battery))
    if len(sys.argv) == 4 and sys.argv[1:3] == ["wait", "--state-dir"] and sys.argv[3]:
        sys.exit(wait_for_wall_power(state_dir=sys.argv[3], check_battery=check_battery))
    if sys.argv[1:]:
        sys.exit("usage: battery-notice.py [battery | wall | wait [--state-dir DIR]]")
    payload = json.load(sys.stdin)
    antigravity = "hookEventName" in payload
    event = payload["hookEventName"] if antigravity else payload["hook_event_name"]
    if event == "Stop":
        if antigravity:
            if payload.get("continuationActive"):
                return
            if payload.get("terminationReason") not in (None, "", "NO_TOOL_CALL"):
                return
            message = titles().last_antigravity_message(payload.get("transcriptPath"))
            transcript_path = payload.get("transcriptPath") or ""
            state_dir = antigravity_state_dir(payload)
            decision = "continue"
        else:
            message = payload.get("last_assistant_message")
            transcript_path = payload["transcript_path"]
            state_dir = None
            decision = "block"
        if titles().footer_state(message) != "🪫":
            return
        reason = None
        if check_battery():
            if antigravity and not waiter_pid(state_dir):
                reason = ANTIGRAVITY_NOT_WAITING
        elif notice(transcript_path, False, state_dir=state_dir):
            reason = WALL
        if reason:
            json.dump({"decision": decision, "reason": reason}, sys.stdout,
                      ensure_ascii=False)
        return
    if antigravity:
        context = notice(
            payload.get("transcriptPath") or "",
            check_battery(),
            state_dir=antigravity_state_dir(payload),
            battery_message=ANTIGRAVITY_BATTERY,
        )
        if context:
            json.dump({
                "injectSteps": [
                    {"systemMessage": {"systemMessage": context}},
                ],
            }, sys.stdout, ensure_ascii=False)
        return
    context = notice(payload["transcript_path"], check_battery(),
                     payload.get("agent_id"),
                     event == "SessionStart")
    if context:
        json.dump({"hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": context,
        }}, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
