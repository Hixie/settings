#!/usr/bin/env python3
"""Cases for battery-notice.py, the hook that tells each agent in a session
when the computer runs on battery power and when it is back on wall power.

Run it with no arguments. Most cases load the hook as a module and give its
notice function a transcript and a power source for each step, checking
what it says to tell the agent. The rest run the hook as a program: as
Claude Code and Antigravity do, on the power source that "pmset -g ps"
reports and with simulated power sources, and as github-hookbar does when
the power source changes, with made-up session records and a stand-in for
send-claude-session that records what it is asked to send. It reports one
line per case. The exit status is 0 when every case passed and 1 otherwise.
"""

import ctypes
import importlib.util
import json
import multiprocessing
import os
import select
import signal
import subprocess
import sys
import tempfile

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "battery-notice.py")
spec = importlib.util.spec_from_file_location("battery_notice", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

BATTERY, WALL = hook.BATTERY, hook.WALL
ANTIGRAVITY_BATTERY = hook.ANTIGRAVITY_BATTERY
ANTIGRAVITY_NOT_WAITING = hook.ANTIGRAVITY_NOT_WAITING

PROMPT, TOOL, START = "UserPromptSubmit", "PostToolUse", "SessionStart"

# (description, session, subagent or None for the main conversation, hook
# event, whether the computer is on battery, what to tell the agent or None)
STEPS = [
    ("cleared on wall power", "one", None, START, False, None),
    ("first prompt on wall power", "one", None, PROMPT, False, None),
    ("tool call on wall power", "one", None, TOOL, False, None),
    ("unplugged", "one", None, TOOL, True, BATTERY),
    ("still on battery", "one", None, TOOL, True, None),
    ("subagent on battery", "one", "a", TOOL, True, BATTERY),
    ("same subagent still on battery", "one", "a", TOOL, True, None),
    ("main conversation after the subagent", "one", None, PROMPT, True, None),
    ("compacted on battery", "one", None, START, True, BATTERY),
    ("tool call after compacting on battery", "one", None, TOOL, True, None),
    ("new session cleared on battery", "two", None, START, True, BATTERY),
    ("first prompt of that session", "two", None, PROMPT, True, None),
    ("first prompt of a new session", "three", None, PROMPT,
     True, BATTERY),
    ("plugged in", "one", None, TOOL, False, WALL),
    ("still on wall power", "one", None, PROMPT, False, None),
    ("subagent told about the battery, on wall power", "one", "a", TOOL, False,
     WALL),
    ("subagent never told about the battery, on wall power", "one", "b", TOOL,
     False, None),
    ("unplugged again", "one", None, TOOL, True, BATTERY),
    ("compacted after being plugged in", "two", None, START, False, None),
    ("tool call after compacting on wall power", "two", None, TOOL, False, None),
    ("unplugged after compacting", "two", None, TOOL, True, BATTERY),
]


def transcript(directory, session):
    return os.path.join(directory, session + ".jsonl")


def step_notice(directory, session, subagent, event, battery):
    return hook.notice(transcript(directory, session), battery, subagent,
                       event == START)


def battery_notice(directory):
    return hook.notice(transcript(directory, "parallel"), True)


def parallel_notices(count):
    """Asks for the notice from COUNT processes at once, as for parallel tool
    calls in a new session on battery, and returns how many of them said to
    tell the agent."""
    with tempfile.TemporaryDirectory() as directory:
        with multiprocessing.get_context("spawn").Pool(count) as pool:
            results = pool.map(battery_notice, [directory] * count, 1)
    return sum(1 for result in results if result)


def record_path(transcript_path):
    return os.path.join(os.path.splitext(transcript_path)[0], "battery-notice")


def record(transcript_path, told):
    """Records that the main conversation of the session whose transcript is
    TRANSCRIPT_PATH was told TOLD ("battery", "", or None for nothing
    recorded)."""
    if told is not None:
        os.makedirs(os.path.dirname(record_path(transcript_path)), exist_ok=True)
        with open(record_path(transcript_path), "w", encoding="utf-8") as f:
            f.write(told)


def recorded(transcript_path):
    """What is recorded for the main conversation of the session whose
    transcript is TRANSCRIPT_PATH, or None when nothing is."""
    if not os.path.exists(record_path(transcript_path)):
        return None
    with open(record_path(transcript_path), encoding="utf-8") as f:
        return f.read()


def environment(**variables):
    """The current environment with VARIABLES."""
    return {**os.environ, **variables}


def run_program(data, told=None):
    """Runs the hook as Claude Code does with the payload DATA, after
    recording that the agent was told TOLD, and returns the exit status,
    standard output and standard error, and what is recorded afterwards."""
    record(data["transcript_path"], told)
    run = subprocess.run([sys.executable, HOOK], input=json.dumps(data),
                         capture_output=True, text=True)
    return run.returncode, run.stdout, run.stderr, recorded(data["transcript_path"])


def context_output(event, context):
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": event, "additionalContext": context,
    }}, ensure_ascii=False)


def check(description, expected, actual):
    print("%s %s" % ("PASS" if expected == actual else "FAIL", description))
    if expected != actual:
        print("  expected %r, got %r" % (expected, actual))
    return expected == actual


def program_cases(battery):
    """Checks the hook run as Claude Code runs it, on the current power
    source, BATTERY."""
    passed = True
    now = "battery" if battery else ""
    with tempfile.TemporaryDirectory() as directory:
        data = {"session_id": "change", "hook_event_name": PROMPT,
                "transcript_path": transcript(directory, "change")}
        passed &= check(
            "program at a prompt after the power source changed",
            (0, context_output(PROMPT, BATTERY if battery else WALL), "", now),
            run_program(data, "" if battery else "battery"))
        data = {"session_id": "same", "hook_event_name": PROMPT,
                "transcript_path": transcript(directory, "same")}
        passed &= check("program at a prompt with no change", (0, "", "", now),
                        run_program(data, now))
    return passed


# (session, whether its process runs, status, title, what it was told,
# whether it is to be sent the wall power notice on wall power, what it is
# told afterwards on wall power)
SESSIONS = [
    ("blocked", True, "idle", "X1, ℂX1: 🪫 Wait for power", "battery", True, ""),
    ("blocked-alone", True, "idle", "🪫 Wait for power", "battery", True, ""),
    ("never-told", True, "idle", "X2: 🪫 Wait for power", "", False, ""),
    ("busy", True, "busy", "X3: 🪫 Wait for power", "battery", False, "battery"),
    ("other-state", True, "idle", "X4: 🐤 Look at this", "battery", False,
     "battery"),
    ("in-summary", True, "idle", "X5: 🐤 Explain 🪫", "battery", False, "battery"),
    ("stopped", False, "idle", "X6: 🪫 Wait for power", "battery", False,
     "battery"),
]


def sessions_home(home, send_status=0):
    """Makes, in the home directory HOME, the sessions in SESSIONS, two
    records that cannot be read, and a stand-in for send-claude-session that
    exits with SEND_STATUS and records what it is asked to send. Returns the
    processes standing in for the sessions' processes, which the caller
    ends, and the sessions' transcripts."""
    claude = os.path.join(home, ".claude")
    os.makedirs(os.path.join(claude, "sessions"))
    os.makedirs(os.path.join(home, "bin"))
    with open(os.path.join(home, "bin", "send-claude-session"), "w") as f:
        f.write('#!/bin/sh\nprintf "%%s|%%s|%%s\\n" "$1" "$2" "$3" >> %s\n'
                "exit %d\n" % (os.path.join(home, "sent"), send_status))
    os.chmod(os.path.join(home, "bin", "send-claude-session"), 0o755)
    processes = []
    transcripts = []
    contents = [{"sessionId": session, "status": status, "name": title}
                for session, _, status, title, _, _, _ in SESSIONS]
    for content in contents + ["{", {"status": "idle", "name": "🪫 No ID"}]:
        process = subprocess.Popen(["cat"], stdin=subprocess.PIPE)
        processes.append(process)
        with open(os.path.join(claude, "sessions", "%d.json" % process.pid),
                  "w", encoding="utf-8") as f:
            f.write(content if isinstance(content, str) else json.dumps(content))
    for (session, running, _, _, told, _, _), process in zip(SESSIONS, processes):
        if not running:
            process.stdin.close()
            process.wait()
        transcripts.append(os.path.join(claude, "projects", "p", session + ".jsonl"))
        os.makedirs(os.path.dirname(transcripts[-1]), exist_ok=True)
        open(transcripts[-1], "w").close()
        record(transcripts[-1], told)
    return processes, transcripts


def end(processes):
    for process in processes:
        if process.poll() is None:
            process.stdin.close()
            process.wait()


def sent(home):
    """What the stand-in for send-claude-session was asked to send, one line
    for each, in order."""
    if not os.path.exists(os.path.join(home, "sent")):
        return []
    with open(os.path.join(home, "sent"), encoding="utf-8") as f:
        return sorted(f.read().splitlines())


def wake(send_status=0):
    """Runs wake_blocked_sessions among the sessions in SESSIONS. Returns
    whether it says every notice was sent, what it sent, and what each
    session is told afterwards."""
    with tempfile.TemporaryDirectory() as home:
        processes, transcripts = sessions_home(home, send_status)
        try:
            result = hook.wake_blocked_sessions(
                os.path.join(home, ".claude"),
                os.path.join(home, "bin", "send-claude-session"),
                os.path.join(home, ".gemini", "antigravity", "brain"))
        finally:
            end(processes)
        return result, sent(home), [recorded(path) for path in transcripts]


def run_hookbar(argument):
    """Runs the hook as github-hookbar does, with ARGUMENT, among the
    sessions in SESSIONS. Returns the exit status, what it sent, and what
    each session is told afterwards."""
    with tempfile.TemporaryDirectory() as home:
        processes, transcripts = sessions_home(home)
        try:
            run = subprocess.run(
                [sys.executable, HOOK, argument], capture_output=True,
                env={**os.environ, "HOME": home,
                     "CLAUDE_CONFIG_DIR": os.path.join(home, ".claude"),
                     "ANTIGRAVITY_APP_DATA_DIR": os.path.join(home, ".gemini", "antigravity")})
        finally:
            end(processes)
        return run.returncode, sent(home), [recorded(path) for path in transcripts]


def hookbar_cases(battery):
    """Checks waking blocked sessions, and the hook run as github-hookbar
    runs it on the current power source, BATTERY."""
    passed = True
    woken = sorted("battery-notice|%s|%s" % (entry[0], WALL)
                   for entry in SESSIONS if entry[5])
    told_before = [entry[4] for entry in SESSIONS]
    told_after = [entry[6] for entry in SESSIONS]
    passed &= check("waking wakes only idle running sessions blocked and told",
                    (True, woken, told_after), wake())
    passed &= check("a session that send-claude-session cannot reach is still "
                    "owed the notice", (False, woken, told_before), wake(1))
    for argument in ["wall", "battery"]:
        passed &= check(
            "%s on %s power" % (argument, "battery" if battery else "wall"),
            (0, [], told_before) if battery else (0, woken, told_after),
            run_hookbar(argument))
    run = subprocess.run([sys.executable, HOOK, "sideways"], capture_output=True)
    passed &= check("another argument is refused", 1, run.returncode)
    return passed


def block(reason):
    return json.dumps({"decision": "block", "reason": reason},
                      ensure_ascii=False)


# (description, last assistant message, whether a Stop hook already kept
# the agent going, what the agent was told, what the hook prints and leaves
# recorded on battery, and the same on wall power)
STOPS = [
    ("blocked and told", "Blocked.\n\n🪫 0xE8", False, "battery",
     ("", "battery"), (block(WALL), "")),
    ("blocked and never told", "Blocked.\n🪫 0xE8", False, "", ("", ""),
     ("", "")),
    ("in another state and told", "Done.\n🐤 0xE8", False, "battery",
     ("", "battery"), ("", "battery")),
    ("in 🔋 and told", "Waiting.\n🔋 0xEC", False, "battery",
     ("", "battery"), ("", "battery")),
    ("with 🪫 above the last line", "Was 🪫.\n🐤 0xE8", False, "battery",
     ("", "battery"), ("", "battery")),
    ("blocked and told, kept going before", "Blocked.\n🪫 0xEC", True,
     "battery", ("", "battery"), (block(WALL), "")),
]


def stop_cases(battery):
    """Checks the hook run as Claude Code runs it at Stop, on the current
    power source, BATTERY."""
    passed = True
    with tempfile.TemporaryDirectory() as directory:
        for description, message, active, told, on_battery, on_wall in STOPS:
            data = {"session_id": description, "hook_event_name": "Stop",
                    "transcript_path": transcript(directory, description),
                    "stop_hook_active": active,
                    "last_assistant_message": message}
            output, after = on_battery if battery else on_wall
            passed &= check(
                "program at a stop %s, on %s power"
                % (description, "battery" if battery else "wall"),
                (0, output, "", after),
                run_program(data, told))
    return passed


def run_hook_with_power(payload, simulated_battery, argv=(), env=None):
    """Runs battery-notice.py main(check_battery=...) in a subprocess with
    check_battery returning SIMULATED_BATTERY."""
    code = (
        "import importlib.util, sys\n"
        "spec = importlib.util.spec_from_file_location('bn', sys.argv[1])\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(mod)\n"
        "sim = sys.argv[2] == '1'\n"
        "sys.argv = [sys.argv[1], *sys.argv[3:]]\n"
        "mod.main(check_battery=lambda: sim)\n"
    )
    return subprocess.run(
        [sys.executable, "-c", code, HOOK, "1" if simulated_battery else "0", *argv],
        input=None if payload is None else json.dumps(payload),
        capture_output=True, text=True,
        env=env if env is not None else environment(),
    )


def antigravity_cases(battery):
    passed = True
    with tempfile.TemporaryDirectory() as directory:
        app_data = os.path.join(directory, "antigravity")
        brain = os.path.join(app_data, "brain")
        artifact = os.path.join(brain, "conv-1")
        scratch = os.path.join(artifact, "scratch")
        tpath = os.path.join(artifact, ".system_generated", "logs", "transcript.jsonl")
        os.makedirs(os.path.dirname(tpath), exist_ok=True)
        os.makedirs(scratch, exist_ok=True)
        state_file = os.path.join(scratch, "battery-notice")
        payload = {
            "conversationId": "conv-1",
            "transcriptPath": tpath,
            "artifactDirectoryPath": artifact,
            "hookEventName": "PreInvocation",
        }

        # Exercise PreInvocation on BOTH simulated battery and wall power
        for sim_battery, initial, expected_msg, expected_after in (
            (True, "", ANTIGRAVITY_BATTERY, "battery"),
            (False, "battery", WALL, ""),
        ):
            with open(state_file, "w", encoding="utf-8") as handle:
                handle.write(initial)
            run = run_hook_with_power(payload, sim_battery)
            expected_out = json.dumps(
                {"injectSteps": [{"systemMessage": {"systemMessage": expected_msg}}]},
                ensure_ascii=False,
            )
            with open(state_file, encoding="utf-8") as handle:
                after = handle.read()
            passed &= check(
                "antigravity PreInvocation switching to %s" % ("battery" if sim_battery else "wall"),
                (0, expected_out, "", expected_after),
                (run.returncode, run.stdout, run.stderr, after),
            )

        # PreInvocation with no power change emits nothing
        with open(state_file, "w", encoding="utf-8") as handle:
            handle.write("battery")
        run = run_hook_with_power(payload, True)
        passed &= check("antigravity PreInvocation with no power change emits nothing",
                        (0, "", ""), (run.returncode, run.stdout, run.stderr))

        with open(tpath, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "type": "PLANNER_RESPONSE",
                "content": "Waiting.\n\n🪫 0x0115",
            }) + "\n")
        stop_payload = {
            "conversationId": "conv-1",
            "transcriptPath": tpath,
            "artifactDirectoryPath": artifact,
            "hookEventName": "Stop",
            "continuationActive": False,
            "terminationReason": "NO_TOOL_CALL",
        }
        # Unlocked lock file must not count as a running waiter
        wait_lock = os.path.join(scratch, hook.ANTIGRAVITY_WAIT_LOCK)
        open(wait_lock, "wb").close()
        passed &= check("unlocked battery-wait.lock is ignored", None, hook.waiter_pid(scratch))

        # Stop in 🪫 on wall power continues with WALL, then emits nothing once cleared
        with open(state_file, "w", encoding="utf-8") as handle:
            handle.write("battery")
        run = run_hook_with_power(stop_payload, False)
        passed &= check(
            "antigravity Stop in 🪫 on wall power continues with WALL",
            (0, json.dumps({"decision": "continue", "reason": WALL}, ensure_ascii=False), ""),
            (run.returncode, run.stdout, run.stderr),
        )
        run = run_hook_with_power(stop_payload, False)
        passed &= check(
            "antigravity Stop in 🪫 on wall power emits nothing once already cleared",
            (0, "", ""),
            (run.returncode, run.stdout, run.stderr),
        )

        # Stop in 🪫 on battery without a waiter continues with NOT_WAITING
        with open(state_file, "w", encoding="utf-8") as handle:
            handle.write("battery")
        run = run_hook_with_power(stop_payload, True)
        passed &= check(
            "antigravity Stop in 🪫 on battery without waiter continues with ANTIGRAVITY_NOT_WAITING",
            (0, json.dumps({"decision": "continue", "reason": ANTIGRAVITY_NOT_WAITING}, ensure_ascii=False), ""),
            (run.returncode, run.stdout, run.stderr),
        )

        # Stop in 🔋 is handled by longrun.py hook, so battery-notice.py emits nothing
        battery_tpath = os.path.join(directory, "freezing-transcript.jsonl")
        with open(battery_tpath, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "type": "PLANNER_RESPONSE",
                "content": "Waiting.\n\n🔋 0x0116",
            }) + "\n")
        for sim_battery in (True, False):
            run = run_hook_with_power(dict(stop_payload, transcriptPath=battery_tpath), sim_battery)
            passed &= check(
                "antigravity Stop in 🔋 on %s emits nothing" % ("battery" if sim_battery else "wall"),
                (0, "", ""),
                (run.returncode, run.stdout, run.stderr),
            )

        # Non-NO_TOOL_CALL termination (e.g. USER_CANCELED) does not force continuation
        canceled = dict(stop_payload, terminationReason="USER_CANCELED")
        run = run_hook_with_power(canceled, True)
        passed &= check(
            "antigravity Stop on USER_CANCELED does not force continuation",
            (0, "", ""),
            (run.returncode, run.stdout, run.stderr),
        )

        # wait via ANTIGRAVITY_CONVERSATION_ID exits immediately on wall power (host-independent)
        with open(state_file, "w", encoding="utf-8") as handle:
            handle.write("battery")
        cid_env = environment(ANTIGRAVITY_APP_DATA_DIR=app_data, ANTIGRAVITY_CONVERSATION_ID="conv-1")
        run = run_hook_with_power(None, False, argv=("wait",), env=cid_env)
        with open(state_file, encoding="utf-8") as handle:
            after_wait = handle.read()
        passed &= check(
            "wait via ANTIGRAVITY_CONVERSATION_ID exits immediately on wall power",
            (0, WALL + "\n", "", ""),
            (run.returncode, run.stdout, run.stderr, after_wait),
        )

        # wait rejects missing/invalid conversation ID and bad args
        env_no_cid = {k: v for k, v in environment().items() if k != "ANTIGRAVITY_CONVERSATION_ID"}
        run = subprocess.run([sys.executable, HOOK, "wait"], capture_output=True, text=True, env=env_no_cid)
        passed &= check("wait without ANTIGRAVITY_CONVERSATION_ID or --state-dir fails", 1, run.returncode)
        bad_cid_env = environment(ANTIGRAVITY_APP_DATA_DIR=app_data, ANTIGRAVITY_CONVERSATION_ID="../escape")
        run = subprocess.run([sys.executable, HOOK, "wait"], capture_output=True, text=True, env=bad_cid_env)
        passed &= check("wait with path-traversal ANTIGRAVITY_CONVERSATION_ID fails", 1, run.returncode)
        run = subprocess.run([sys.executable, HOOK, "wait", "--bogus"], capture_output=True, text=True, env=env_no_cid)
        passed &= check("wait with invalid flag fails", 1, run.returncode)

        # Primary kqueue KQ_FILTER_READ path woken via macOS notify_post()
        test_notif = ("com.commonfabric.battery-notice.test.%d" % os.getpid()).encode()
        power_file = os.path.join(directory, "fake-power")
        with open(power_file, "w", encoding="utf-8") as handle:
            handle.write("battery")
        with open(state_file, "w", encoding="utf-8") as handle:
            handle.write("battery")
        ready_r, ready_w = os.pipe()
        os.set_inheritable(ready_w, True)
        child_code = (
            "import importlib.util, os, sys\n"
            "spec = importlib.util.spec_from_file_location('bn', sys.argv[1])\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "power_file, scratch, wfd, notif = sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5].encode()\n"
            "def check():\n"
            "    with open(power_file, encoding='utf-8') as f:\n"
            "        val = f.read().strip() == 'battery'\n"
            "    os.write(wfd, b'B' if val else b'W')\n"
            "    return val\n"
            "sys.exit(mod.wait_for_wall_power(state_dir=scratch, check_battery=check, notification=notif))\n"
        )
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        child = subprocess.Popen(
            [sys.executable, "-c", child_code, HOOK, power_file, scratch, str(ready_w), test_notif.decode()],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            pass_fds=(ready_w,), start_new_session=True,
        )
        os.close(ready_w)
        try:
            os.read(ready_r, 1)
            with open(power_file, "w", encoding="utf-8") as handle:
                handle.write("wall")
            libc.notify_post(test_notif)
            woken_probe = os.read(ready_r, 1)
            out, err = child.communicate()
            passed &= check(
                "notify_post wakes waiter through kqueue KQ_FILTER_READ",
                (b"W", 0, WALL + "\n", ""),
                (woken_probe, child.returncode, out, err),
            )
        finally:
            os.close(ready_r)
            if child.poll() is None:
                child.terminate()
                child.wait()

        # Event-driven wait_for_wall_power: holds POSIX lock (allowing Stop on battery),
        # stays asleep on battery SIGUSR1, rejects duplicate waiter, wakes on wake_blocked_sessions()
        with open(power_file, "w", encoding="utf-8") as handle:
            handle.write("battery")
        with open(state_file, "w", encoding="utf-8") as handle:
            handle.write("battery")
        ready_r, ready_w = os.pipe()
        os.set_inheritable(ready_w, True)
        child = subprocess.Popen(
            [sys.executable, "-c", child_code, HOOK, power_file, scratch, str(ready_w), test_notif.decode()],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            pass_fds=(ready_w,), start_new_session=True,
        )
        os.close(ready_w)
        try:
            first_probe = os.read(ready_r, 1)
            passed &= check("waiter starts on battery and holds POSIX lock",
                            (b"B", child.pid), (first_probe, hook.waiter_pid(scratch)))

            # While waiter holds the lock, Stop in 🪫 on battery allows parking
            run = run_hook_with_power(stop_payload, True)
            passed &= check(
                "antigravity Stop in 🪫 on battery with active waiter allows stop",
                (0, "", ""),
                (run.returncode, run.stdout, run.stderr),
            )

            dup = subprocess.run(
                [sys.executable, HOOK, "wait", "--state-dir", scratch],
                capture_output=True, text=True, env=environment(),
            )
            passed &= check("duplicate waiter exits non-zero",
                            (1, True), (dup.returncode, "already running" in dup.stderr))

            # SIGUSR1 while still on battery re-checks and stays waiting
            os.kill(child.pid, signal.SIGUSR1)
            second_probe = os.read(ready_r, 1)
            passed &= check("SIGUSR1 on battery re-checks and stays waiting",
                            (b"B", None), (second_probe, child.poll()))

            # Switch to wall power and wake via wake_blocked_sessions()
            with open(power_file, "w", encoding="utf-8") as handle:
                handle.write("wall")
            empty_claude = os.path.join(directory, "empty-claude")
            os.makedirs(empty_claude, exist_ok=True)
            hook.wake_blocked_sessions(
                claude_dir=empty_claude,
                antigravity_brain=brain,
            )
            third_probe = os.read(ready_r, 1)
            out, err = child.communicate()
            with open(state_file, encoding="utf-8") as handle:
                after_wake = handle.read()
            passed &= check(
                "wake_blocked_sessions wakes Antigravity waiter on wall power",
                (b"W", 0, WALL + "\n", "", ""),
                (third_probe, child.returncode, out, err, after_wake),
            )
        finally:
            os.close(ready_r)
            if child.poll() is None:
                child.terminate()
                child.wait()

        # Both SIGTERM and SIGINT exit cleanly without printing WALL or clearing battery-notice
        for sig in (signal.SIGTERM, signal.SIGINT):
            with open(power_file, "w", encoding="utf-8") as handle:
                handle.write("battery")
            with open(state_file, "w", encoding="utf-8") as handle:
                handle.write("battery")
            ready_r, ready_w = os.pipe()
            os.set_inheritable(ready_w, True)
            child = subprocess.Popen(
                [sys.executable, "-c", child_code, HOOK, power_file, scratch, str(ready_w), test_notif.decode()],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                pass_fds=(ready_w,),
            )
            os.close(ready_w)
            try:
                os.read(ready_r, 1)
                os.kill(child.pid, sig)
                out, err = child.communicate()
                with open(state_file, encoding="utf-8") as handle:
                    after_sig = handle.read()
                passed &= check(
                    "%s terminates waiter without printing WALL or clearing state" % sig.name,
                    (128 + int(sig), "", "", "battery"),
                    (child.returncode, out, err, after_sig),
                )
            finally:
                os.close(ready_r)
                if child.poll() is None:
                    child.kill()
                    child.wait()

        # When the owner process exits (even through an intermediate shell in
        # the waiter's process group, as in Antigravity's run_command), the
        # waiter exits with status 1, prints nothing, releases its lock, and
        # leaves battery-notice intact.
        with open(power_file, "w", encoding="utf-8") as handle:
            handle.write("battery")
        with open(state_file, "w", encoding="utf-8") as handle:
            handle.write("battery")
        ready_r, ready_w = os.pipe()
        result_r, result_w = os.pipe()
        os.set_inheritable(ready_w, True)
        os.set_inheritable(result_w, True)
        wrapper_code = (
            "import json, os, subprocess, sys\n"
            "wfd, rfd = int(sys.argv[1]), int(sys.argv[2])\n"
            "p = subprocess.Popen(sys.argv[3:], stdout=subprocess.PIPE, "
            "stderr=subprocess.PIPE, text=True, pass_fds=(wfd,))\n"
            "os.close(wfd)\n"
            "out, err = p.communicate()\n"
            "os.write(rfd, json.dumps({'pid': p.pid, 'rc': p.returncode, 'out': out, 'err': err}).encode())\n"
            "os.close(rfd)\n"
        )
        owner_code = (
            "import os, subprocess, sys\n"
            "wfd, rfd = int(sys.argv[1]), int(sys.argv[2])\n"
            "subprocess.Popen(sys.argv[3:], pass_fds=(wfd, rfd), start_new_session=True)\n"
            "os.close(wfd)\n"
            "os.close(rfd)\n"
            "sys.stdin.read()\n"
        )
        owner = subprocess.Popen(
            [
                sys.executable, "-c", owner_code, str(ready_w), str(result_w),
                sys.executable, "-c", wrapper_code, str(ready_w), str(result_w),
                sys.executable, "-c", child_code, HOOK, power_file, scratch,
                str(ready_w), test_notif.decode(),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            pass_fds=(ready_w, result_w),
            start_new_session=True,
        )
        os.close(ready_w)
        os.close(result_w)
        try:
            probe = os.read(ready_r, 1)
            before_pid = hook.waiter_pid(scratch)
            passed &= check(
                "waiter under intermediate shell starts and holds lock before owner exits",
                (b"B", True),
                (probe, before_pid is not None and before_pid > 0),
            )
            owner.stdin.close()
            owner.communicate()
            with os.fdopen(result_r, "rb") as rf:
                raw_result = rf.read().decode("utf-8")
            result_r = None
            res_data = json.loads(raw_result) if raw_result else {}
            with open(state_file, encoding="utf-8") as handle:
                after_owner_exit = handle.read()
            passed &= check(
                "waiter exits 1 and releases lock when owner process exits",
                (1, "", "", None, "battery"),
                (
                    res_data.get("rc"),
                    res_data.get("out"),
                    res_data.get("err"),
                    hook.waiter_pid(scratch),
                    after_owner_exit,
                ),
            )
        finally:
            os.close(ready_r)
            if result_r is not None:
                os.close(result_r)
            if owner.poll() is None:
                owner.kill()
                owner.communicate()

    with open(os.path.join(os.path.dirname(os.path.dirname(HOOK)),
                           "gemini", "config", "hooks.json"), encoding="utf-8") as f:
        gemini_hooks = json.load(f)
    passed &= check(
        "gemini hooks.json registers battery-notice on PreInvocation and Stop",
        (True, True),
        (
            any(os.path.basename(h["command"]) == os.path.basename(HOOK)
                for h in gemini_hooks["battery-notice"]["PreInvocation"]),
            any(os.path.basename(h["command"]) == os.path.basename(HOOK)
                for h in gemini_hooks["battery-notice"]["Stop"]),
        ),
    )
    passed &= check(
        "gemini hooks.json registers longrun hook on Stop",
        True,
        any(h["command"].endswith("/longrun/longrun.py hook")
            for h in gemini_hooks["longrun"]["Stop"]),
    )
    return passed


def main():
    passed = True
    with tempfile.TemporaryDirectory() as directory:
        for description, session, subagent, event, battery, expected in STEPS:
            actual = step_notice(directory, session, subagent, event, battery)
            passed &= check(description, expected, actual)
    passed &= check("parallel tool calls report a change once", 1,
                    parallel_notices(16))
    pmset = subprocess.run(["pmset", "-g", "ps"], capture_output=True,
                           text=True, check=True).stdout
    battery = "'Battery Power'" in pmset
    passed &= check("IOKit reports the power source pmset reports", battery,
                    hook.on_battery())
    passed &= program_cases(battery)
    passed &= hookbar_cases(battery)
    passed &= stop_cases(battery)
    passed &= antigravity_cases(battery)
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
