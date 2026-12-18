#!/usr/bin/env python3
"""Cases for start-claude-session, which writes a transcript holding a
prompt, has the Claude app import it as a new session, and asks a running
session to send the new session its first message.

Run it with no arguments. Each case makes a home directory and runs
start-claude-session there with stand-ins for open, agent-sessions and
send-claude-session, so no case touches the Claude app, and with no gate on
starting sessions or a stand-in for one. The stand-in for open adds the
app's record of the session, as the app does, unless a case says otherwise.
It reports one line per case. The exit status is 0 when every case passed
and 1 otherwise. One case waits the 30 seconds that start-claude-session
gives the app.
"""

import json
import os
import re
import subprocess
import sys
import tempfile

START_SESSION = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "bin", "start-claude-session")

KICK = ("Send this message to session %s with "
        "mcp__ccd_session_mgmt__send_message: Begin work on the request in your "
        "first message.")

HUBS = [{"status": "dormant", "cliSessionId": "hub1"},
        {"status": "running"},
        {"status": "running", "cliSessionId": "hub2"},
        {"status": "running", "cliSessionId": "hub3"}]


def stand_in(path, script):
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + script)
    os.chmod(path, 0o755)


GATE = {"allow": "",
        "deny": 'printf "%s\\n" \'{"hookSpecificOutput": {"permissionDecision": '
                '"deny", "permissionDecisionReason": "It opens with C:\\\\code.\\n'
                'Pick another worktree."}}\'\n',
        "waive": 'echo \'{"systemMessage": "Session worktree checks waived: '
                 'because"}\'\n',
        "fail": "exit 1\n"}


def start(arguments, hubs=HUBS, opens="import", send_status=0, folder="work",
          gate=None, sessions_status=0):
    """Runs start-claude-session with ARGUMENTS, with FOLDER (a folder in the
    home directory, made through a symbolic link) in place of "FOLDER".
    agent-sessions lists HUBS as the sessions in the 🛰️ state and exits with
    SESSIONS_STATUS. open adds the
    app's record of the session if OPENS is "import", does nothing if it is
    "ignore", and fails if it is "fail". send-claude-session exits with
    SEND_STATUS. With GATE, a stand-in for the gate on starting sessions
    records what it is given and then does what GATE names: "allow",
    "deny", "waive" or "fail"; or, if GATE is "unexecutable", a gate that
    cannot be run exists. Returns the exit status, what it printed, the
    transcripts it wrote, each read as a list of JSON records, and what the
    stand-ins were given: the links opened, and the arguments of each run of
    agent-sessions and send-claude-session, after the gate's input."""
    with tempfile.TemporaryDirectory() as home:
        home = os.path.realpath(home)
        bin_ = os.path.join(home, "bin")
        tools = os.path.join(home, "tools")
        log = os.path.join(home, "log")
        os.makedirs(bin_)
        os.makedirs(tools)
        os.makedirs(os.path.join(home, "real-work"))
        os.symlink(os.path.join(home, "real-work"), os.path.join(home, "work"))
        with open(os.path.join(home, "hubs.json"), "w") as f:
            json.dump(hubs, f)
        stand_in(os.path.join(bin_, "agent-sessions"),
                 'echo "agent-sessions $*" >> "$HOME/log"\ncat "$HOME/hubs.json"\n'
                 "exit %d\n" % sessions_status)
        stand_in(os.path.join(bin_, "send-claude-session"),
                 'printf "send-claude-session\\n%%s\\n%%s\\n%%s\\n" "$@" >> "$HOME/log"\n'
                 "exit %d\n" % send_status)
        stand_in(os.path.join(tools, "open"), {
            "import": 'echo "open $*" >> "$HOME/log"\n'
                      'records="$HOME/Library/Application Support/Claude/'
                      'claude-code-sessions/account/org"\n'
                      'mkdir -p "$records"\n'
                      'echo "{}" > "$records/local_${2#claude://resume?session=}.json"\n',
            "ignore": 'echo "open $*" >> "$HOME/log"\n',
            "fail": 'echo "open $*" >> "$HOME/log"\nexit 1\n'}[opens])
        if gate:
            hooks = os.path.join(home, ".claude", "hooks")
            os.makedirs(hooks)
            stand_in(os.path.join(hooks, "spawn-task-gate.py"),
                     'cat >> "$HOME/log"\n' + GATE.get(gate, ""))
            if gate == "unexecutable":
                os.chmod(os.path.join(hooks, "spawn-task-gate.py"), 0o644)
        environment = {key: value for key, value in os.environ.items()
                       if key not in ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_SESSION_ID")}
        run = subprocess.run(
            [START_SESSION] + [os.path.join(home, folder) if argument == "FOLDER"
                               else argument for argument in arguments],
            capture_output=True, cwd=home,
            env={**environment, "HOME": home, "PATH": tools + ":" + environment["PATH"],
                 **({"CLAUDE_CODE_SESSION_ID": "caller"} if gate else {})})
        transcripts = {}
        projects = os.path.join(home, ".claude", "projects")
        for directory, _, names in os.walk(projects):
            for name in names:
                with open(os.path.join(directory, name)) as f:
                    transcripts[os.path.join(os.path.relpath(directory, projects),
                                             name)] = [json.loads(line) for line in f]
        calls = open(log).read() if os.path.exists(log) else ""
        return (run.returncode, run.stdout.decode(), run.stderr.decode(),
                transcripts, calls.replace(home, "HOME"))


def check(description, expected, actual):
    print("%s %s" % ("PASS" if expected == actual else "FAIL", description))
    if expected != actual:
        print("  expected %r, got %r" % (expected, actual))
    return expected == actual


def started(result, mode="auto", prompt="do the thing", kick="hub2", lookup=True,
            title=None, gated=None):
    """Whether RESULT is that of a session started in the folder "real-work"
    with PROMPT, MODE and TITLE, if any, and of KICK, if any, being asked to
    send it its first message, after looking up the relay hub if LOOKUP. With
    GATED, the gate was first given that input. Returns the problems found,
    or None."""
    status, out, err, transcripts, calls = result
    if status != 0 or err or len(transcripts) != 1:
        return ("status, error output, or transcripts", status, err, transcripts)
    (path, records), = transcripts.items()
    session = path.rsplit("/", 1)[-1][:-len(".jsonl")]
    record = records[0]
    folder = record.get("cwd", "")
    expected_calls = ((json.dumps(gated, separators=(",", ":"), ensure_ascii=False) + "\n"
                       if gated else "")
                      + ("agent-sessions list --state 🛰️ --harness claude --json\n"
                       if lookup else "")
                      + "open -g claude://resume?session=%s\n" % session
                      + ("send-claude-session\nstart-claude-session\n%s\n%s\n"
                         % (kick, KICK % ("local_" + session)) if kick else ""))
    problems = [
        out == "local_%s\n" % session or ("output", out),
        path == "%s/%s.jsonl" % (re.sub("[^a-zA-Z0-9]", "-", folder), session)
        or ("path", path),
        folder.endswith("/real-work") or ("folder", folder),
        (record.get("sessionId"), record.get("permissionMode"), record.get("type"),
         record.get("message")) == (session, mode, "user",
                                    {"role": "user", "content": prompt})
        or ("record", record),
        records[1:] == ([{"type": "custom-title", "customTitle": title,
                          "sessionId": session}] if title else [])
        or ("title", records[1:]),
        calls == expected_calls or ("calls", calls)]
    problems = [problem for problem in problems if problem is not True]
    return problems or None


def main():
    passed = True
    passed &= check("the first running relay hub that has an ID is asked",
                    None, started(start(["FOLDER", "do the thing"])))
    passed &= check("--kick-via names the session to ask",
                    None, started(start(["--kick-via", "other", "FOLDER", "do the thing"]),
                                  kick="other", lookup=False))
    passed &= check("--no-kick asks no one",
                    None, started(start(["--no-kick", "FOLDER", "do the thing"]),
                                  kick=None, lookup=False))
    passed &= check("--mode sets the permission mode",
                    None, started(start(["--mode", "plan", "FOLDER", "do the thing"]),
                                  mode="plan"))
    passed &= check("a prompt with quotes, lines and a leading dash",
                    None, started(start(["--", "FOLDER", '-say "hi"\nthen go']),
                                  prompt='-say "hi"\nthen go'))
    passed &= check("--title names the session",
                    None, started(start(["--title", "A: 🍄 Do it", "FOLDER",
                                         "do the thing"]), title="A: 🍄 Do it"))
    gated = {"session_id": "caller", "cwd": "HOME",
             "tool_name": "mcp__ccd_session__start_session",
             "tool_input": {"initiation": "user_asked", "title": "A: 🍄 Do it",
                            "prompt": "do the thing"}}
    passed &= check("the gate is given the call and allows it",
                    None, started(start(["--title", "A: 🍄 Do it", "FOLDER",
                                         "do the thing"], gate="allow"),
                                  title="A: 🍄 Do it", gated=gated))
    status, out, err, transcripts, calls = start(
        ["--title", "A: 🍄 Do it", "FOLDER", "do the thing"], gate="waive")
    passed &= check("the reason for a waiver is printed",
                    (0, "Session worktree checks waived: because\n", 1),
                    (status, err, len(transcripts)))
    gated["tool_input"]["title"] = ""
    passed &= check("the gate's refusal is printed and nothing is started",
                    (2, "", "start-claude-session: the session was not started.\n\n"
                     "It opens with C:\\code.\nPick another worktree.\n", {},
                     json.dumps(gated, separators=(",", ":"), ensure_ascii=False) + "\n"),
                    start(["FOLDER", "do the thing"], gate="deny"))
    status, out, err, transcripts, calls = start(["FOLDER", "do the thing"],
                                                 gate="fail")
    passed &= check("a gate that fails starts nothing",
                    (1, True, {}), (status, err.endswith("spawn-task-gate.py failed\n"),
                                    transcripts))
    status, out, err, transcripts, calls = start(["FOLDER", "do the thing"],
                                                 gate="unexecutable")
    passed &= check("a gate that cannot be run starts nothing",
                    (1, True, {}), (status, err.endswith("spawn-task-gate.py failed\n"),
                                    transcripts))
    passed &= check("agent-sessions fails",
                    (1, "", "start-claude-session: agent-sessions failed\n", {}),
                    start(["FOLDER", "do the thing"], sessions_status=1)[:4])
    passed &= check("no running relay hub",
                    (1, "", "start-claude-session: no running Claude session is in "
                     "the 🛰️ state; give --kick-via or --no-kick\n", {},
                     "agent-sessions list --state 🛰️ --harness claude --json\n"),
                    start(["FOLDER", "do the thing"], hubs=HUBS[:2]))
    status, out, err, transcripts, calls = start(["FOLDER", "do the thing"],
                                                 send_status=1)
    passed &= check("the relay hub cannot be sent the message",
                    (3, True, ""), (status, out.startswith("local_"), err))
    status, out, err, transcripts, calls = start(["FOLDER", "do the thing"],
                                                 opens="fail")
    passed &= check("the link cannot be opened",
                    (1, "", "", 1, False),
                    (status, out, err, len(transcripts), "send-claude-session" in calls))
    status, out, err, transcripts, calls = start(["FOLDER", "do the thing"],
                                                 opens="ignore")
    passed &= check("the app does not import the session",
                    (1, "", True, False),
                    (status, out, err.startswith("start-claude-session: the app did "
                                                 "not import session "),
                     "send-claude-session" in calls))
    for description, arguments in [
            ("bypassPermissions mode", ["--mode", "bypassPermissions", "FOLDER", "x"]),
            ("both --kick-via and --no-kick",
             ["--kick-via", "other", "--no-kick", "FOLDER", "x"]),
            ("--mode with no mode", ["--mode"]),
            ("an empty --kick-via", ["--kick-via", "", "FOLDER", "x"]),
            ("an unknown option", ["--frobnicate", "FOLDER", "x"]),
            ("an empty prompt", ["FOLDER", ""]),
            ("too few arguments", ["FOLDER"])]:
        status, out, err, transcripts, calls = start(arguments)
        passed &= check(description, (2, "", {}, ""), (status, out, transcripts, calls))
    status, out, err, transcripts, calls = start(["FOLDER", "x"], folder="missing")
    passed &= check("a folder that does not exist", (2, True, ""),
                    (status, err.endswith("/missing is not a folder\n"), calls))
    sys.exit(0 if passed else 1)


main()
