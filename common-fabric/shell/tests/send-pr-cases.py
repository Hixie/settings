#!/usr/bin/env python3
"""Cases for send-pr, which finds the session working on a pull request by
the worktree identifier of the pull request's checkout.

Run it with no arguments. Each case makes a home directory with checkouts,
records of running Claude sessions, records the Claude app keeps of
stopped sessions, and a Codex state database of threads, puts a stand-in for pr-worktree there that answers with
the case's checkout, and runs send-pr -n, which describes the session it
finds without sending anything. It reports one line per case. The exit
status is 0 when every case passed and 1 otherwise.
"""

import json
import os
import select
import sqlite3
import subprocess
import sys
import tempfile

SEND_PR = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "bin", "send-pr")
SEND_ANTIGRAVITY = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "bin", "send-antigravity-session")

URL = "https://github.com/commonfabric/cfs/pull/1"

FOLDERS = ["dev/commonfabric/labs/C1", "dev/commonfabric/cfs/E3",
           "dev/commonfabric/weaver/A1"]

# Symbolic links from the former names of renamed repositories.
LINKS = {"dev/commonfabric/loom": "cfs",
         "dev/commonfabric/commonfabric-weaver": "weaver"}

# Each case: a description, the checkout pr-worktree answers with, the titles
# of the running Claude sessions, the titles of stopped sessions the Claude
# app keeps records of, and a phrase send-pr's output is to carry.
CASES = [
    ("cfs worktree", "dev/commonfabric/cfs/E3", ["ℂE3: 🧱 Fix it"], [],
     "Claude session: ℂE3: 🧱 Fix it"),
    ("cfs worktree under its former mark", "dev/commonfabric/cfs/E3",
     ["𝛌E3: 🧱 Fix it", "E3: 🧱 Labs"], [],
     "no session lists ℂE3 in its title"),
    ("cfs worktree under its former Greek mark", "dev/commonfabric/cfs/E3",
     ["C1, λE3: 🧱 Fix it"], [], "no session lists ℂE3 in its title"),
    ("cfs worktree through its former directory", "dev/commonfabric/loom/E3",
     ["ℂE3: 🧱 Fix it"], [], "Claude session: ℂE3: 🧱 Fix it"),
    ("cfs worktree listed under a mark of no repository",
     "dev/commonfabric/cfs/E3", ["ℭE3: 🧱 Fix it"], [],
     "no session lists ℂE3 in its title"),
    ("cfs worktree beside its former mark", "dev/commonfabric/cfs/E3",
     ["ℂE3: 🧱 Fix it", "𝛌E3: 🧱 Fix it again"], [],
     "Claude session: ℂE3: 🧱 Fix it"),
    ("cfs worktree in two titles", "dev/commonfabric/cfs/E3",
     ["ℂE3: 🧱 Fix it", "C1, ℂE3: 🧱 Fix it again"], [],
     "several sessions list ℂE3"),
    ("weaver worktree", "dev/commonfabric/weaver/A1", ["ωA1: 🧱 Fix it"], [],
     "Claude session: ωA1: 🧱 Fix it"),
    ("weaver worktree through its former directory",
     "dev/commonfabric/commonfabric-weaver/A1", ["ωA1: 🧱 Fix it"], [],
     "Claude session: ωA1: 🧱 Fix it"),
    ("labs worktree", "dev/commonfabric/labs/C1",
     ["ℂC1: 🧱 Other", "C1: 🧱 Fix it"], [], "Claude session: C1: 🧱 Fix it"),
    ("stopped session", "dev/commonfabric/cfs/E3", [],
     ["ℂE3: 🧱 Fix it", "ℂE4: 🧱 Other"], "local_0  ℂE3: 🧱 Fix it"),
    ("stopped session under the former mark", "dev/commonfabric/cfs/E3", [],
     ["𝛌E3: 🧱 Fix it"], "no session lists ℂE3 in its title"),
    ("cfs worktree in two titles, one introspecting",
     "dev/commonfabric/cfs/E3", ["ℂE3: 💭 Fix it", "C1, ℂE3: 🧱 Fix it again"],
     [], "Claude session: C1, ℂE3: 🧱 Fix it again"),
    ("cfs worktree only in an introspecting title", "dev/commonfabric/cfs/E3",
     ["ℂE3:💭 Fix it"], [], "no session lists ℂE3 in its title"),
    ("stopped introspecting session", "dev/commonfabric/cfs/E3", [],
     ["ℂE3: 💭 Fix it"], "no session lists ℂE3 in its title"),
]

# Each case: a description, the checkout pr-worktree answers with, the titles
# of unarchived Codex threads, most recently used first, and a phrase
# send-pr's output is to carry.
CODEX_CASES = [
    ("Codex thread", "dev/commonfabric/cfs/E3",
     ["C1: 🧱 Other", "ℂE3: 🧱 Fix it", "ℂE3: 🧱 Fixed it before"],
     "Codex session: ℂE3: 🧱 Fix it"),
    ("Codex thread older than an introspecting one", "dev/commonfabric/cfs/E3",
     ["ℂE3: 💭 Fix it", "ℂE3: 🧱 Fix it"], "Codex session: ℂE3: 🧱 Fix it"),
    ("Codex thread only introspecting", "dev/commonfabric/cfs/E3",
     ["ℂE3: 💭 Fix it"], "no session lists ℂE3 in its title"),
]

# Each case: a description, the checkout pr-worktree answers with, the titles
# of unarchived Antigravity conversations (most recently modified first),
# and a phrase send-pr's output is to carry.
ANTIGRAVITY_CASES = [
    ("Antigravity conversation", "dev/commonfabric/cfs/E3",
     ["C1: 🧱 Other", "ℂE3: 🧱 Fix it", "ℂE3: 🧱 Fixed it before"],
     "Antigravity session: ℂE3: 🧱 Fix it"),
    ("Antigravity conversation older than an introspecting one",
     "dev/commonfabric/cfs/E3",
     ["ℂE3: 💭 Fix it", "ℂE3: 🧱 Fix it"],
     "Antigravity session: ℂE3: 🧱 Fix it"),
    ("Antigravity conversation only introspecting", "dev/commonfabric/cfs/E3",
     ["ℂE3: 💭 Fix it"], "no session lists ℂE3 in its title"),
]


def send_pr(checkout, running, stopped, threads=(), conversations=()):
    """Runs send-pr -n with pr-worktree answering CHECKOUT, a folder under
    the home directory, while Claude sessions with the titles RUNNING run,
    the Claude app keeps records of stopped sessions with the titles
    STOPPED, Codex has unarchived threads with the titles THREADS, and
    Antigravity has unarchived conversations with the titles CONVERSATIONS,
    most recently used first. Returns what send-pr wrote, on both its
    outputs."""
    with tempfile.TemporaryDirectory() as directory:
        home = os.path.realpath(directory)
        for folder in FOLDERS:
            os.makedirs(os.path.join(home, folder))
        for link, target in LINKS.items():
            os.symlink(target, os.path.join(home, link))
        os.makedirs(os.path.join(home, "bin"))
        stub = os.path.join(home, "bin", "pr-worktree")
        with open(stub, "w") as f:
            f.write("#!/bin/sh\nprintf '%%s\\n' '%s'\n"
                    % os.path.join(home, checkout))
        os.chmod(stub, 0o755)
        os.makedirs(os.path.join(home, ".codex"))
        database = sqlite3.connect(os.path.join(home, ".codex",
                                                "state_1.sqlite"))
        with database:
            database.execute("create table threads (id text, name text,"
                             " archived integer, recency_at_ms integer)")
            database.executemany("insert into threads values (?, ?, 0, ?)",
                                 [("t%d" % number, title, -number)
                                  for number, title in enumerate(threads)])
        database.close()
        agy_dir = os.path.join(home, ".gemini", "antigravity")
        os.makedirs(agy_dir)
        agy_db = sqlite3.connect(os.path.join(agy_dir, "conversation_summaries.db"))
        with agy_db:
            agy_db.execute(
                "create table conversation_summaries (conversation_id text, "
                "title text, nesting_depth integer, last_modified_time text)"
            )
            agy_db.execute(
                "create table conversations_fts (conversation_id text, archived integer)"
            )
            agy_db.executemany(
                "insert into conversation_summaries values (?, ?, 0, ?)",
                [("a%d" % number, title, "2026-12-14 20:%02d:00+00:00" % (59 - number))
                 for number, title in enumerate(conversations)],
            )
            agy_db.executemany(
                "insert into conversations_fts values (?, 0)",
                [("a%d" % number,) for number in range(len(conversations))],
            )
        agy_db.close()
        sessions = os.path.join(home, ".claude", "sessions")
        os.makedirs(sessions)
        processes = []
        records = os.path.join(home, "Library", "Application Support", "Claude",
                               "claude-code-sessions", "account", "org")
        os.makedirs(records)
        try:
            for number, title in enumerate(running):
                process = subprocess.Popen(["cat"], stdin=subprocess.PIPE)
                processes.append(process)
                with open(os.path.join(sessions, "%d.json" % process.pid),
                          "w") as f:
                    json.dump({"sessionId": "s%d" % number, "name": title}, f)
            for number, title in enumerate(stopped):
                with open(os.path.join(records, "local_%d.json" % number),
                          "w", encoding="utf-8") as f:
                    json.dump({"sessionId": "local_%d" % number,
                               "title": title}, f, ensure_ascii=False)
            environment = {key: value for key, value in os.environ.items()
                           if key not in ("CLAUDE_CONFIG_DIR", "CODEX_HOME",
                                          "ANTIGRAVITY_APP_DATA_DIR")}
            run = subprocess.run([SEND_PR, "-n", URL], capture_output=True,
                                 text=True, env={**environment, "HOME": home})
        finally:
            for process in processes:
                process.stdin.close()
                process.wait()
        return run.stdout + run.stderr


def wait_for_socket(inbox_dir, sock_path, lock_path, proc):
    """Block on kqueue events until waiter has finished listen() and marked LOCK_PATH ready."""
    os.makedirs(inbox_dir, exist_ok=True)
    dir_fd = os.open(inbox_dir, os.O_RDONLY)
    lock_fd = None
    kq = select.kqueue()

    def ready():
        return (
            proc.poll() is not None
            or (
                os.path.exists(sock_path)
                and os.path.exists(lock_path)
                and os.path.getsize(lock_path) > 0
            )
        )

    try:
        events = [select.kevent(dir_fd, select.KQ_FILTER_VNODE,
                                select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                                select.KQ_NOTE_WRITE)]
        try:
            kq.control(events + [select.kevent(proc.pid, select.KQ_FILTER_PROC,
                                               select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                                               select.KQ_NOTE_EXIT)], 0)
        except ProcessLookupError:
            kq.control(events, 0)
        while not ready():
            if lock_fd is None and os.path.exists(lock_path):
                lock_fd = os.open(lock_path, os.O_RDONLY)
                kq.control([select.kevent(lock_fd, select.KQ_FILTER_VNODE,
                                          select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                                          select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND)], 0)
                if ready():
                    break
            triggered = kq.control(None, 3)
            if any(ev.filter == select.KQ_FILTER_PROC for ev in triggered):
                proc.wait()
                break
    finally:
        kq.close()
        if lock_fd is not None:
            os.close(lock_fd)
        os.close(dir_fd)


def antigravity_delivery_cases():
    """Checks send-pr without -n delivering to a live Antigravity inbox waiter
    and failing cleanly when no waiter is running."""
    failures = 0
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        home = os.path.realpath(directory)
        os.makedirs(os.path.join(home, "dev/commonfabric/cfs/E3"))
        os.makedirs(os.path.join(home, "bin"))
        stub = os.path.join(home, "bin", "pr-worktree")
        with open(stub, "w") as f:
            f.write("#!/bin/sh\nprintf '%%s\\n' '%s'\n"
                    % os.path.join(home, "dev/commonfabric/cfs/E3"))
        os.chmod(stub, 0o755)
        os.symlink(SEND_ANTIGRAVITY, os.path.join(home, "bin", "send-antigravity-session"))
        agy_dir = os.path.join(home, ".gemini", "antigravity")
        os.makedirs(agy_dir)
        agy_db = sqlite3.connect(os.path.join(agy_dir, "conversation_summaries.db"))
        with agy_db:
            agy_db.execute(
                "create table conversation_summaries (conversation_id text, "
                "title text, nesting_depth integer, last_modified_time text)"
            )
            agy_db.execute(
                "create table conversations_fts (conversation_id text, archived integer)"
            )
            agy_db.execute(
                "insert into conversation_summaries values "
                "('conv-e3', 'ℂE3: 🐤 Fix it', 0, '2026-12-15 12:00:00+00:00')"
            )
            agy_db.execute("insert into conversations_fts values ('conv-e3', 0)")
        agy_db.close()

        env = {key: value for key, value in os.environ.items()
               if key not in ("CLAUDE_CONFIG_DIR", "CODEX_HOME",
                              "ANTIGRAVITY_APP_DATA_DIR")}
        env["HOME"] = home

        # Without a waiter, send-pr fails cleanly.
        run = subprocess.run([SEND_PR, URL], capture_output=True, text=True, env=env)
        passed = run.returncode != 0 and "no running Antigravity session conv-e3" in run.stderr
        failures += not passed
        print("%s %s" % ("PASS" if passed else "FAIL",
                         "Antigravity delivery without waiter fails cleanly"))
        if not passed:
            print("     rc=%r stderr=%r" % (run.returncode, run.stderr))

        # With a live waiter, send-pr delivers "babysit URL" and waiter prints it.
        inbox_dir = os.path.join(agy_dir, "inbox")
        sock_path = os.path.join(inbox_dir, "conv-e3.sock")
        lock_path = os.path.join(inbox_dir, "conv-e3.lock")
        waiter = subprocess.Popen(
            [SEND_ANTIGRAVITY, "wait", "--conversation", "conv-e3"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
            start_new_session=True,
        )
        try:
            wait_for_socket(inbox_dir, sock_path, lock_path, waiter)
            run = subprocess.run([SEND_PR, URL], capture_output=True, text=True, env=env)
            if run.returncode != 0:
                waiter.terminate()
            out, err = waiter.communicate()
        finally:
            if waiter.poll() is None:
                waiter.terminate()
                waiter.wait()
        expected_msg = (
            '<cross-session-message from="send-pr">\n'
            "babysit %s\n</cross-session-message>\n" % URL
        )
        passed = (
            run.returncode == 0
            and ("Sent: babysit " + URL) in run.stdout
            and waiter.returncode == 0
            and out == expected_msg
            and err == ""
        )
        failures += not passed
        print("%s %s" % ("PASS" if passed else "FAIL",
                         "Antigravity delivery wakes live waiter with babysit URL"))
        if not passed:
            print("     send-pr=(%r, %r, %r) waiter=(%r, %r, %r)"
                  % (run.returncode, run.stdout, run.stderr,
                     waiter.returncode, out, err))
    return failures


def main():
    failures = 0
    cases = [(description, checkout, (running, stopped), phrase)
             for description, checkout, running, stopped, phrase in CASES]
    cases += [(description, checkout, ([], [], threads), phrase)
              for description, checkout, threads, phrase in CODEX_CASES]
    cases += [(description, checkout, ([], [], (), conversations), phrase)
              for description, checkout, conversations, phrase in ANTIGRAVITY_CASES]
    for description, checkout, sessions, phrase in cases:
        output = send_pr(checkout, *sessions)
        passed = phrase in output
        failures += not passed
        print("%s %s" % ("PASS" if passed else "FAIL", description))
        if not passed:
            print("     expected %r in:\n     %s"
                  % (phrase, output.strip().replace("\n", "\n     ")))
    failures += antigravity_delivery_cases()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
