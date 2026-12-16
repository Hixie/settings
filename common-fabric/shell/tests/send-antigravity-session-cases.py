#!/usr/bin/env python3
"""Cases for send-antigravity-session, which sends a message to a running
Antigravity conversation through a per-conversation Unix socket waiter,
waits for one without polling, and reminds conversations ending in 🐤 with
a worktree to run the waiter.

Run it with no arguments. It reports one line per case. The exit status is
0 when every case passed and 1 otherwise.
"""

import http.server
import importlib.machinery
import importlib.util
import json
import os
import select
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading

SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "bin",
    "send-antigravity-session",
)
HOOKS_JSON = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "system-prompts",
    "gemini",
    "config",
    "hooks.json",
)

loader = importlib.machinery.SourceFileLoader("send_antigravity_session", SCRIPT)
spec = importlib.util.spec_from_loader(loader.name, loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)


def check(description, expected, actual):
    print("%s %s" % ("PASS" if expected == actual else "FAIL", description))
    if expected != actual:
        print("  expected %r, got %r" % (expected, actual))
    return expected == actual


def wait_until(directory, lock_path, proc, predicate):
    """Block on kqueue directory, lock-file, and child-exit events until PREDICATE() is true."""
    parent = os.path.dirname(directory)
    os.makedirs(parent, exist_ok=True)
    parent_fd = os.open(parent, os.O_RDONLY)
    dir_fd = None
    lock_fd = None
    kq = select.kqueue()
    try:
        events = [
            select.kevent(
                parent_fd,
                select.KQ_FILTER_VNODE,
                select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                select.KQ_NOTE_WRITE,
            )
        ]
        try:
            kq.control(
                events
                + [
                    select.kevent(
                        proc.pid,
                        select.KQ_FILTER_PROC,
                        select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                        select.KQ_NOTE_EXIT,
                    )
                ],
                0,
            )
        except ProcessLookupError:
            kq.control(events, 0)
        while not predicate():
            added = False
            if dir_fd is None and os.path.isdir(directory):
                dir_fd = os.open(directory, os.O_RDONLY)
                kq.control(
                    [
                        select.kevent(
                            dir_fd,
                            select.KQ_FILTER_VNODE,
                            select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                            select.KQ_NOTE_WRITE,
                        )
                    ],
                    0,
                )
                added = True
            if lock_fd is None and os.path.exists(lock_path):
                lock_fd = os.open(lock_path, os.O_RDONLY)
                kq.control(
                    [
                        select.kevent(
                            lock_fd,
                            select.KQ_FILTER_VNODE,
                            select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                            select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND,
                        )
                    ],
                    0,
                )
                added = True
            if added and predicate():
                break
            triggered = kq.control(None, 4)
            if any(ev.filter == select.KQ_FILTER_PROC for ev in triggered):
                proc.wait()
                break
    finally:
        kq.close()
        if lock_fd is not None:
            os.close(lock_fd)
        if dir_fd is not None:
            os.close(dir_fd)
        os.close(parent_fd)


def clean_env(**overrides):
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in (
            "ANTIGRAVITY_APP_DATA_DIR",
            "ANTIGRAVITY_CONVERSATION_ID",
            "ANTIGRAVITY_LS_ADDRESS",
            "ANTIGRAVITY_CSRF_TOKEN",
        )
    }
    env.update(overrides)
    return env


def start_waiter(app_data, cid, use_env_cid=False):
    if use_env_cid:
        args = [sys.executable, SCRIPT, "wait"]
        env = clean_env(ANTIGRAVITY_APP_DATA_DIR=app_data, ANTIGRAVITY_CONVERSATION_ID=cid)
    else:
        args = [sys.executable, SCRIPT, "wait", "--conversation", cid]
        env = clean_env(ANTIGRAVITY_APP_DATA_DIR=app_data)
    proc = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        start_new_session=True,
    )
    inbox_dir = os.path.join(app_data, "inbox")
    lock_path = os.path.join(inbox_dir, cid + ".lock")
    wait_until(
        inbox_dir,
        lock_path,
        proc,
        lambda: mod.is_waiting(cid, app_data) or proc.poll() is not None,
    )
    return proc


def send_and_wait_cases():
    passed = True
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        app_data = os.path.join(directory, "agy")
        inbox = os.path.join(app_data, "inbox")
        cid = "11111111-2222-3333-4444-555555555555"
        sock_path = os.path.join(inbox, cid + ".sock")
        lock_path = os.path.join(inbox, cid + ".lock")
        env = clean_env(ANTIGRAVITY_APP_DATA_DIR=app_data)

        # Waiter creates a missing inbox directory with mode 0700.
        init_waiter = start_waiter(app_data, cid)
        try:
            passed &= check(
                "waiter creates missing inbox directory with 0700 permissions",
                0o700,
                stat.S_IMODE(os.stat(inbox).st_mode),
            )
        finally:
            init_waiter.terminate()
            init_waiter.wait()

        # Sending before any waiter is running fails cleanly.
        res = subprocess.run(
            [sys.executable, SCRIPT, "send-pr", cid, "babysit url"],
            capture_output=True,
            text=True,
            env=env,
        )
        passed &= check(
            "send without waiter fails with clear message",
            (1, True),
            (res.returncode, "no running Antigravity session" in res.stderr),
        )

        # Oversized message is rejected upfront by send_message.
        try:
            mod.send_message("send-pr", cid, "x" * mod.MAX_MESSAGE_BYTES, base_dir=app_data)
            big_err = ""
        except SystemExit as exc:
            big_err = str(exc)
        passed &= check(
            "oversized message is rejected before connecting",
            True,
            "exceeds" in big_err,
        )

        # Non-ok acknowledgement is reported as unacknowledged.
        ack_cid = "bad-ack"
        ack_sock = os.path.join(inbox, ack_cid + ".sock")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as fake:
            fake.bind(ack_sock)
            fake.listen(1)

            def serve_bad_ack():
                conn, _ = fake.accept()
                with conn:
                    conn.recv(4096)
                    conn.sendall(b"error\n")

            thread = threading.Thread(target=serve_bad_ack)
            thread.start()
            bad_ack = subprocess.run(
                [sys.executable, SCRIPT, "send-pr", ack_cid, "hi"],
                capture_output=True,
                text=True,
                env=env,
            )
            thread.join()
        os.unlink(ack_sock)
        passed &= check(
            "non-ok reply is reported as unacknowledged",
            (1, True),
            (bad_ack.returncode, "did not acknowledge" in bad_ack.stderr),
        )

        # is_waiting returns False for unlocked lock file and locked file whose
        # contents do not match the lock holder's PID (0-byte or stale PID).
        stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        stale.bind(sock_path)
        stale.close()
        with open(lock_path, "wb") as handle:
            handle.write(b"1")
        passed &= check("is_waiting ignores unlocked lock file", False, mod.is_waiting(cid, app_data))
        for content, desc in ((b"", "0-byte"), (b"999999", "stale-PID")):
            holder_code = (
                "import fcntl, os, struct, sys\n"
                "fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)\n"
                "with open(fd, 'r+b') as f:\n"
                "    fcntl.fcntl(f, fcntl.F_SETLK, struct.pack('qqihh', 0, 0, 0, fcntl.F_WRLCK, os.SEEK_SET))\n"
                "    f.seek(0); f.truncate(); f.write(sys.argv[2].encode()); f.flush()\n"
                "    sys.stdout.write('R\\n'); sys.stdout.flush()\n"
                "    sys.stdin.read()\n"
            )
            holder = subprocess.Popen(
                [sys.executable, "-c", holder_code, lock_path, content.decode()],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
            try:
                holder.stdout.readline()
                passed &= check(
                    "is_waiting ignores locked %s lock file" % desc,
                    False,
                    mod.is_waiting(cid, app_data),
                )
            finally:
                holder.stdin.close()
                holder.wait()

        waiter = start_waiter(app_data, cid, use_env_cid=True)
        try:
            mode = stat.S_IMODE(os.stat(sock_path).st_mode)
            passed &= check("waiter replaces stale socket with 0600 socket", 0o600, mode)

            # Duplicate waiter is rejected while first waiter holds lock.
            dup = subprocess.run(
                [sys.executable, SCRIPT, "wait", "--conversation", cid],
                capture_output=True,
                text=True,
                env=env,
            )
            passed &= check(
                "duplicate waiter exits non-zero",
                (1, True),
                (dup.returncode, "already running" in dup.stderr),
            )

            # Empty disconnect gets error and waiter stays alive.
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.connect(sock_path)
                conn.shutdown(socket.SHUT_WR)
                empty_reply = conn.recv(64)
            passed &= check(
                "empty disconnect gets error and waiter stays alive",
                (b"error\n", None),
                (empty_reply, waiter.poll()),
            )

            # Bad clients (invalid UTF-8, malformed JSON, non-dict, missing
            # fields, oversized) get error while waiter keeps listening.
            for bad in (
                b"\xff\xfe\n",
                b"{not json\n",
                b'"just a string"\n',
                b'{"from": "x"}\n',
                b'{"from": 1, "message": "hi"}\n',
                b"x" * (mod.MAX_MESSAGE_BYTES + 16),
            ):
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                    conn.connect(sock_path)
                    try:
                        conn.sendall(bad)
                        conn.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass
                    reply = conn.recv(64)
                passed &= check(
                    "bad delivery (%d bytes) gets error and waiter stays alive" % len(bad),
                    (b"error\n", None),
                    (reply, waiter.poll()),
                )

            # Valid delivery with XML chars in sender and multiline UTF-8 message.
            send_res = subprocess.run(
                [sys.executable, SCRIPT, 'a & "b"', cid, "line 1\nbabysit 🐤"],
                capture_output=True,
                text=True,
                env=env,
            )
            if send_res.returncode != 0:
                waiter.terminate()
            out, err = waiter.communicate()
            passed &= check(
                "valid delivery wakes waiter with escaped sender and UTF-8 body",
                (
                    0,
                    "",
                    0,
                    '<cross-session-message from="a &amp; &quot;b&quot;">\n'
                    "line 1\nbabysit 🐤\n</cross-session-message>\n",
                    "",
                    False,
                ),
                (
                    send_res.returncode,
                    send_res.stderr,
                    waiter.returncode,
                    out,
                    err,
                    os.path.exists(sock_path),
                ),
            )
        finally:
            if waiter.poll() is None:
                waiter.terminate()
                waiter.wait()

        # Sender literally named "wait" works in 3-arg send mode.
        waiter2 = start_waiter(app_data, cid)
        try:
            send_res = subprocess.run(
                [sys.executable, SCRIPT, "wait", cid, "hello"],
                capture_output=True,
                text=True,
                env=env,
            )
            if send_res.returncode != 0:
                waiter2.terminate()
            out, _ = waiter2.communicate()
            passed &= check(
                'sender named "wait" delivers normally',
                (0, 0, '<cross-session-message from="wait">\nhello\n</cross-session-message>\n'),
                (send_res.returncode, waiter2.returncode, out),
            )
        finally:
            if waiter2.poll() is None:
                waiter2.terminate()
                waiter2.wait()

        # SIGTERM interrupts waiter even when a client holds the socket open silently.
        stalled_waiter = start_waiter(app_data, cid)
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as silent:
                silent.connect(sock_path)
                os.kill(stalled_waiter.pid, signal.SIGTERM)
                out, err = stalled_waiter.communicate()
            passed &= check(
                "SIGTERM interrupts waiter blocked on silent client and removes socket",
                (128 + int(signal.SIGTERM), "", "", False),
                (stalled_waiter.returncode, out, err, os.path.exists(sock_path)),
            )
        finally:
            if stalled_waiter.poll() is None:
                stalled_waiter.kill()
                stalled_waiter.wait()

        # SIGTERM and SIGINT exit cleanly with 128 + sig and unlink the socket.
        for sig in (signal.SIGTERM, signal.SIGINT):
            proc = start_waiter(app_data, cid)
            try:
                os.kill(proc.pid, sig)
                out, err = proc.communicate()
                passed &= check(
                    "%s stops waiter cleanly and removes socket" % sig.name,
                    (128 + int(sig), "", "", False),
                    (proc.returncode, out, err, os.path.exists(sock_path)),
                )
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()

        # When the owner process exits (even through an intermediate shell in
        # the waiter's process group, as in Antigravity's run_command), the
        # waiter exits with status 1, prints nothing, removes the socket, and
        # releases the lock.
        result_r, result_w = os.pipe()
        os.set_inheritable(result_w, True)
        wrapper_code = (
            "import json, os, subprocess, sys\n"
            "rfd = int(sys.argv[1])\n"
            "p = subprocess.Popen(sys.argv[2:], stdout=subprocess.PIPE, "
            "stderr=subprocess.PIPE, text=True)\n"
            "out, err = p.communicate()\n"
            "os.write(rfd, json.dumps({'rc': p.returncode, 'out': out, 'err': err}).encode())\n"
            "os.close(rfd)\n"
        )
        owner_code = (
            "import os, subprocess, sys\n"
            "rfd = int(sys.argv[1])\n"
            "subprocess.Popen(sys.argv[2:], pass_fds=(rfd,), start_new_session=True)\n"
            "os.close(rfd)\n"
            "sys.stdin.read()\n"
        )
        owner = subprocess.Popen(
            [
                sys.executable, "-c", owner_code, str(result_w),
                sys.executable, "-c", wrapper_code, str(result_w),
                sys.executable, SCRIPT, "wait", "--conversation", cid,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            pass_fds=(result_w,),
            start_new_session=True,
        )
        os.close(result_w)
        try:
            # Watch both lock/inbox readiness AND result_r EOF (in case waiter exits early).
            kq = select.kqueue()
            dir_fd = os.open(inbox, os.O_RDONLY)
            lock_fd = None
            try:
                kq.control(
                    [
                        select.kevent(dir_fd, select.KQ_FILTER_VNODE,
                                      select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                                      select.KQ_NOTE_WRITE),
                        select.kevent(result_r, select.KQ_FILTER_READ,
                                      select.KQ_EV_ADD),
                    ],
                    0,
                )
                ready = False
                while not ready:
                    if mod.is_waiting(cid, app_data):
                        ready = True
                        break
                    if lock_fd is None and os.path.exists(lock_path):
                        lock_fd = os.open(lock_path, os.O_RDONLY)
                        kq.control(
                            [select.kevent(lock_fd, select.KQ_FILTER_VNODE,
                                           select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                                           select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND)],
                            0,
                        )
                        if mod.is_waiting(cid, app_data):
                            ready = True
                            break
                    triggered = kq.control(None, 4)
                    if any(ev.filter == select.KQ_FILTER_READ for ev in triggered):
                        break
            finally:
                kq.close()
                if lock_fd is not None:
                    os.close(lock_fd)
                os.close(dir_fd)

            passed &= check(
                "waiter under intermediate shell starts and listens before owner exits",
                True,
                ready,
            )
            owner.stdin.close()
            owner.communicate()
            with os.fdopen(result_r, "rb") as rf:
                raw_result = rf.read().decode("utf-8")
            result_r = None
            res_data = json.loads(raw_result) if raw_result else {}
            passed &= check(
                "waiter exits 1 and cleans up when owner process exits",
                (1, "", "", False, False),
                (
                    res_data.get("rc"),
                    res_data.get("out"),
                    res_data.get("err"),
                    mod.is_waiting(cid, app_data),
                    os.path.exists(sock_path),
                ),
            )
        finally:
            if result_r is not None:
                os.close(result_r)
            if owner.poll() is None:
                owner.kill()
                owner.communicate()

        # Argument and ID validation (including NUL bytes and overly long path).
        for desc, argv, expected_code in (
            ("too few arguments", ["send-pr", cid], 2),
            ("too many arguments", ["a", "b", "c", "d"], 2),
            ("wait without conversation ID or env", ["wait"], 1),
            ("wait with path-traversal ID", ["wait", "--conversation", "../x"], 1),
            ("send with path-traversal ID", ["send-pr", "../x", "hi"], 1),
        ):
            res = subprocess.run(
                [sys.executable, SCRIPT, *argv],
                capture_output=True,
                text=True,
                env=env,
            )
            passed &= check(desc, expected_code, res.returncode)
        passed &= check("validate_conversation_id rejects non-string", False, mod.validate_conversation_id(123))
        passed &= check("validate_conversation_id rejects NUL byte", False, mod.validate_conversation_id("a\x00b"))

        long_dir = os.path.join(directory, "x" * 110)
        long_env = clean_env(ANTIGRAVITY_APP_DATA_DIR=long_dir)
        bind_long = subprocess.run(
            [sys.executable, SCRIPT, "wait", "--conversation", cid],
            capture_output=True,
            text=True,
            env=long_env,
        )
        passed &= check(
            "wait reports bind path-too-long cleanly without traceback",
            (1, True, False),
            (bind_long.returncode, "failed to bind" in bind_long.stderr, "Traceback" in bind_long.stderr),
        )
        send_long = subprocess.run(
            [sys.executable, SCRIPT, "send-pr", cid, "hi"],
            capture_output=True,
            text=True,
            env=long_env,
        )
        passed &= check(
            "send reports connect path-too-long cleanly without false no-session error",
            (1, True, False),
            (
                send_long.returncode,
                "failed to connect" in send_long.stderr,
                "no running Antigravity session" in send_long.stderr,
            ),
        )
    return passed


def hook_cases():
    passed = True
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        app_data = os.path.join(directory, "antigravity")
        inbox = os.path.join(app_data, "inbox")
        os.makedirs(inbox, mode=0o700)
        db_path = os.path.join(app_data, "conversation_summaries.db")
        db = sqlite3.connect(db_path)
        with db:
            db.execute(
                "create table conversation_summaries ("
                "conversation_id text, title text, nesting_depth integer)"
            )
            db.executemany(
                "insert into conversation_summaries values (?, ?, ?)",
                [
                    ("wt1", "W1: 🐤 Fix parser", 0),
                    ("wt2", "W1, ℂW1, ωY1: 🐤 Multi repo", 0),
                    ("wt-settings", "settings: 🐤 Configure Antigravity", 0),
                    ("no-wt", "🐤 Review design", 0),
                    ("colon-in-summary", "🐤 Fix: parser", 0),
                    ("sub1", "W1: 🐤 Subagent", 1),
                ],
            )
        db.close()

        def write_transcript(name, records):
            path = os.path.join(directory, name + ".jsonl")
            with open(path, "w", encoding="utf-8") as handle:
                for rec in records:
                    handle.write((rec if isinstance(rec, str) else json.dumps(rec)) + "\n")
            return path

        t_chick = write_transcript(
            "chick",
            [
                {"type": "PLANNER_RESPONSE", "content": "Working.\n🧱 0x0116"},
                '{"type": "PLANNER_RESPONSE"',
                '"PLANNER_RESPONSE"',
                {"type": "PLANNER_RESPONSE", "content": "Ready.\n\n🐤 0x0116"},
                {"type": "USER_INPUT", "note": "PLANNER_RESPONSE", "content": "Done.\n🧱 0x0116"},
                {"type": "PLANNER_RESPONSE", "content": "   "},
            ],
        )
        t_brick = write_transcript(
            "brick",
            [{"type": "PLANNER_RESPONSE", "content": "Was 🐤.\n🧱 0x0116"}],
        )
        t_empty = write_transcript("empty", [])

        env = clean_env(ANTIGRAVITY_APP_DATA_DIR=app_data)

        def run_hook(payload, extra_env=None):
            run_env = {**env, **(extra_env or {})}
            raw = payload if isinstance(payload, str) else json.dumps(payload)
            res = subprocess.run(
                [sys.executable, SCRIPT, "hook"],
                input=raw,
                capture_output=True,
                text=True,
                env=run_env,
                check=True,
            )
            return res.stdout

        expected_continue = json.dumps(
            {"decision": "continue", "reason": mod.NOT_WAITING},
            ensure_ascii=False,
        )

        # Worktree conversations in 🐤 without waiter are reminded.
        for cid in ("wt1", "wt2", "wt-settings"):
            out = run_hook(
                {
                    "hookEventName": "Stop",
                    "conversationId": cid,
                    "transcriptPath": t_chick,
                    "continuationActive": False,
                    "terminationReason": "NO_TOOL_CALL",
                }
            )
            passed &= check(
                "hook reminds %s in 🐤 without waiter" % cid,
                expected_continue,
                out,
            )

        # Stale unlocked socket does not count as a running waiter.
        stale_sock = os.path.join(inbox, "wt1.sock")
        stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        stale.bind(stale_sock)
        stale.close()
        passed &= check(
            "hook ignores stale unlocked socket",
            expected_continue,
            run_hook(
                {
                    "hookEventName": "Stop",
                    "conversationId": "wt1",
                    "transcriptPath": t_chick,
                }
            ),
        )

        # Live waiter allows Stop in 🐤.
        waiter = start_waiter(app_data, "wt1")
        try:
            passed &= check(
                "hook allows Stop in 🐤 when waiter is running",
                "",
                run_hook(
                    {
                        "hookEventName": "Stop",
                        "conversationId": "wt1",
                        "transcriptPath": t_chick,
                    }
                ),
            )
        finally:
            waiter.terminate()
            waiter.wait()

        # Non-worktree, subagent, non-🐤, continuationActive, canceled, bad inputs -> empty.
        for desc, payload in (
            ("no worktree in title", {"hookEventName": "Stop", "conversationId": "no-wt", "transcriptPath": t_chick}),
            ("colon only in summary", {"hookEventName": "Stop", "conversationId": "colon-in-summary", "transcriptPath": t_chick}),
            ("subagent in DB", {"hookEventName": "Stop", "conversationId": "sub1", "transcriptPath": t_chick}),
            ("unknown conversation", {"hookEventName": "Stop", "conversationId": "missing", "transcriptPath": t_chick}),
            ("non-🐤 footer", {"hookEventName": "Stop", "conversationId": "wt1", "transcriptPath": t_brick}),
            ("empty transcript", {"hookEventName": "Stop", "conversationId": "wt1", "transcriptPath": t_empty}),
            ("missing transcript", {"hookEventName": "Stop", "conversationId": "wt1", "transcriptPath": os.path.join(directory, "nope")}),
            ("non-string transcriptPath", {"hookEventName": "Stop", "conversationId": "wt1", "transcriptPath": 0}),
            ("continuationActive true", {"hookEventName": "Stop", "conversationId": "wt1", "transcriptPath": t_chick, "continuationActive": True}),
            ("USER_CANCELED", {"hookEventName": "Stop", "conversationId": "wt1", "transcriptPath": t_chick, "terminationReason": "USER_CANCELED"}),
            ("PreInvocation ignored", {"hookEventName": "PreInvocation", "conversationId": "wt1", "transcriptPath": t_chick}),
            ("missing conversationId", {"hookEventName": "Stop", "transcriptPath": t_chick}),
            ("non-string conversationId", {"hookEventName": "Stop", "conversationId": 42, "transcriptPath": t_chick}),
            ("NUL byte conversationId", {"hookEventName": "Stop", "conversationId": "wt1\x00x", "transcriptPath": t_chick}),
            ("invalid conversationId", {"hookEventName": "Stop", "conversationId": "../wt1", "transcriptPath": t_chick}),
            ("malformed JSON stdin", "{bad"),
            ("non-dict JSON stdin", "[]"),
        ):
            passed &= check("hook skips: " + desc, "", run_hook(payload))

        # Missing DB and corrupt DB fail open cleanly.
        missing_dir = os.path.join(directory, "no-db")
        os.makedirs(missing_dir)
        passed &= check(
            "hook fails open when DB is missing",
            "",
            run_hook(
                {"hookEventName": "Stop", "conversationId": "wt1", "transcriptPath": t_chick},
                extra_env={"ANTIGRAVITY_APP_DATA_DIR": missing_dir},
            ),
        )
        corrupt_dir = os.path.join(directory, "corrupt-db")
        os.makedirs(corrupt_dir)
        with open(os.path.join(corrupt_dir, "conversation_summaries.db"), "w") as handle:
            handle.write("not sqlite")
        passed &= check(
            "hook fails open when DB is corrupt",
            "",
            run_hook(
                {"hookEventName": "Stop", "conversationId": "wt1", "transcriptPath": t_chick},
                extra_env={"ANTIGRAVITY_APP_DATA_DIR": corrupt_dir},
            ),
        )

        # Live ConversationService HTTP path: title, state.summary fallback,
        # subagent, non-dict JSON fallback to SQLite, and HTTP error fallback to SQLite.
        responses = {
            "http-wt": {"annotations": {"title": "W2: 🐤 Via HTTP"}, "metadata": {}},
            "http-summary": {"annotations": {}, "state": {"summary": "W3: 🐤 Via summary"}, "metadata": {}},
            "http-sub": {
                "annotations": {"title": "W2: 🐤 Sub"},
                "metadata": {"parentConversationId": "parent-1"},
            },
            "wt1": None,
        }

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                cid = body.get("conversationId")
                if cid == "wt2":
                    self.send_response(500)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(responses.get(cid, {})).encode("utf-8"))

            def log_message(self, format, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            http_env = {
                "ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:%d" % server.server_address[1],
                "ANTIGRAVITY_CSRF_TOKEN": "tok",
            }
            for desc, cid, expected in (
                ("reads worktree title via ConversationService HTTP", "http-wt", expected_continue),
                ("falls back to state.summary via ConversationService HTTP", "http-summary", expected_continue),
                ("skips subagent reported by ConversationService HTTP", "http-sub", ""),
                ("falls back to SQLite when HTTP returns JSON null", "wt1", expected_continue),
                ("falls back to SQLite on HTTP 500 error", "wt2", expected_continue),
            ):
                passed &= check(
                    "hook " + desc,
                    expected,
                    run_hook(
                        {"hookEventName": "Stop", "conversationId": cid, "transcriptPath": t_chick},
                        extra_env=http_env,
                    ),
                )
        finally:
            server.shutdown()
            server.server_close()

    with open(HOOKS_JSON, encoding="utf-8") as handle:
        gemini_hooks = json.load(handle)
    passed &= check(
        "gemini hooks.json registers send-antigravity-session hook on Stop",
        True,
        any(
            h["command"].endswith("/send-antigravity-session hook")
            for h in gemini_hooks["antigravity-inbox"]["Stop"]
        ),
    )
    return passed


def main():
    passed = True
    passed &= send_and_wait_cases()
    passed &= hook_cases()
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
