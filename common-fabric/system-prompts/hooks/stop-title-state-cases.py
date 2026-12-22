#!/usr/bin/env python3
"""Cases for stop-title-state.py, the Stop hook that compares the footer
line's state emoji with the session title's and, with --worktree-links,
checks Antigravity review-worktree: footer links.
"""

from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest.mock

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stop-title-state.py")
SESSION_ID = "stop-title-state-cases"

_spec = importlib.util.spec_from_file_location("hook", HOOK)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)

FOOTER = "\n\n%s 0x94"

# (description, footer emoji, title, entrypoint, should_block)
CASES = [
    ("matching state, no worktrees", "🧱", "🧱 Fix the thing", "claude-desktop", False),
    ("matching state, worktrees", "🧱", "X3, ℂX3: 🧱 Fix the thing", "claude-desktop", False),
    ("matching state, summary with a colon", "💬", "💬 Review: the parser", "claude-desktop", False),
    ("matching state, unqualified info emoji with colon", "ℹ️", "ℹ Review: the parser", "claude-desktop", False),
    ("matching state, keycap emoji after worktree", "1️⃣", "W1: 1️⃣ Step one", "claude-desktop", False),
    ("matching state, double exclamation after worktree", "‼️", "W1: ‼️ Urgent fix", "claude-desktop", False),
    ("matching state, subdivision flag", "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "W1: 🏴󠁧󠁢󠁥󠁮󠁧󠁿 Fix", "claude-desktop", False),
    ("matching state, trademark and curved arrow", "⤴️", "⤴️ Fix", "claude-desktop", False),
    ("matching state, trademark symbol", "™️", "™️ Fix", "claude-desktop", False),
    ("matching state, stacked without space before parens", "📚", "W2: 📚(W1) Fix", "claude-desktop", False),
    ("matching state, mixed-case main worktree", "🐤", "Infra: 🐤 Red main", "claude-desktop", False),
    ("matching state, single-copy and deno bare worktrees", "🐤", "settings, deno: 🐤 Read", "claude-desktop", False),
    ("matching state, web-weaver main worktree", "🐤", "web-weaver: 🐤 Read code", "claude-desktop", False),
    ("matching state, deno coded worktree", "🐤", "deno2, cliffy3: 🐤 Fix", "claude-desktop", False),
    ("matching state, one worktree with hyphen", "🐤", "labs-G7: 🐤 Fix it", "claude-desktop", False),
    ("matching state, weaver and cfs worktrees", "🦚", "ωU3, ℂ3, ℂX3, INFRA2: 🦚 Fix", "claude-desktop", False),
    ("different state, weaver and cfs worktrees", "🪻", "ωU3,ℂ3: 🦚 Fix", "claude-desktop", True),
    ("matching state, worktree with a dot", "🐤", "INFRAE1, fbrc.social-E0: 🐤 Move jobs", "claude-desktop", False),
    ("different state, worktree with a dot", "🪻", "INFRAE1, fbrc.social-E0: 🐤 Move jobs", "claude-desktop", True),
    ("matching state, summary with a dot and a colon", "💬", "💬 Review fbrc.social-E0: the parser", "claude-desktop", False),
    ("summary emoji after a dot and a colon is not the state", "🐤", "🧱 Make v1.2: 🐤 happy", "claude-desktop", True),
    ("variation selector only in footer", "⚙️", "⚙ Starting", "claude-desktop", False),
    ("variation selector only in title", "⚙", "⚙️ Starting", "claude-desktop", False),
    ("different state, no worktrees", "🐤", "🧱 Fix the thing", "claude-desktop", True),
    ("different state, worktrees", "🪻", "G7: 🧱 Fix the thing", "claude-desktop", True),
    ("summary emoji is not the state", "🐤", "🧱 Make 🐤 happy", "claude-desktop", True),
    ("title without a state", "🧱", "Fix the thing", "claude-desktop", True),
    ("title with colon and non-emoji text after colon", "🧱", "W1: Fix the thing", "claude-desktop", True),
    ("no title", "🧱", None, "claude-desktop", True),
    ("different state outside the desktop app", "🐤", "🧱 Fix", "cli", False),
    ("no session record", "🐤", "", None, False),
    ("joined emoji", "👩‍❤️‍👩", "👩‍❤️‍👩 Fix", "claude-desktop", False),
    ("joined emoji with summary starting with emoji", "👩‍❤️‍👩", "👩‍❤️‍👩 🎉 Party", "claude-desktop", False),
    ("plain emoji with summary starting with emoji", "🧱", "🧱 🎉 Release", "claude-desktop", False),
    ("plain emoji with summary starting with fire", "🧱", "W1: 🧱 🔥 Hotfix", "claude-desktop", False),
    ("plain emoji with summary starting with heart", "🔍", "W1: 🔍 ❤️ Health", "claude-desktop", False),
    ("person state emoji with summary starting with heart", "👩", "👩 ❤️ Health", "claude-desktop", False),
    ("two-part profession joined emoji with summary starting with rocket", "👩‍💻", "W1: 👩‍💻 🚀 Launch", "claude-desktop", False),
    ("joined emoji against its first part", "👩‍❤️‍👩", "👩 Fix", "claude-desktop", True),
    ("first part of joined emoji against joined title", "👩", "👩‍❤️‍👩 Fix", "claude-desktop", True),
    ("first part of heart-on-fire against joined title", "❤️", "❤️‍🔥 Fix", "claude-desktop", True),
    ("first part of brown mushroom against joined title", "🍄", "🍄‍🟫 Fix", "claude-desktop", True),
    ("first part of polar bear against joined title", "🐻", "🐻‍❄️ Fix", "claude-desktop", True),
    ("first part of technologist against joined title", "👩", "👩‍💻 Fix", "claude-desktop", True),
    ("three-person family against four-person family title", "👨‍👩‍👧", "👨‍👩‍👧‍👦 Fix", "claude-desktop", True),
    ("joined emoji after worktrees", "👩‍❤️‍👩", "G7: 👩‍❤️‍👩 Fix", "claude-desktop", False),
    ("different joined emoji", "👩‍❤️‍👩", "👨‍❤️‍👨 Fix", "claude-desktop", True),
    ("flag", "🇨🇭", "G7: 🇨🇭 Fix", "claude-desktop", False),
    ("pineapple", "🍍", "🍍 Fix", "claude-desktop", False),
    ("missing space after colon", "🧱", "W1:🧱 Fix", "claude-desktop", True),
    ("empty item before colon", "🧱", ": 🧱 Fix", "claude-desktop", True),
    ("trailing empty item before colon", "🧱", "W1, : 🧱 Fix", "claude-desktop", True),
    ("capitalized English word before colon rejected", "🐤", "Fix: 🐤 a bug", "claude-desktop", True),
    ("lowercase English word before colon rejected", "🐤", "fix: 🐤 a bug", "claude-desktop", True),
    ("uppercase non-repo hyphen token rejected", "🐤", "UTF-8: 🐤 Fix", "claude-desktop", True),
    ("mixed-case repo prefix before hyphen rejected", "🐤", "Web-W1: 🐤 Fix", "claude-desktop", True),
    ("single-copy repo with worktree code rejected", "🐤", "usable-git-W1: 🐤 Fix", "claude-desktop", True),
    ("unknown repo prefix before hyphen rejected", "🐤", "unknownrepo-W1: 🐤 Fix", "claude-desktop", True),
    ("hyphen after cfs mark rejected", "🐤", "ℂ-W1: 🐤 Fix", "claude-desktop", True),
    ("hyphen after infra mark rejected", "🐤", "INFRA-W1: 🐤 Fix", "claude-desktop", True),
    ("hyphen after deno mark rejected", "🐤", "deno-2: 🐤 Fix", "claude-desktop", True),
    ("dangling hyphen after infra mark rejected", "🐤", "INFRA-: 🐤 Fix", "claude-desktop", True),
    ("reserved zero worktree code rejected", "🐤", "0Z: 🐤 Fix", "claude-desktop", True),
    ("ambiguous lowercase code rejected", "🐤", "c1: 🐤 Fix", "claude-desktop", True),
    ("space-separated words before colon rejected", "🧱", "labs W1: 🧱 Fix", "claude-desktop", True),
    ("hash inside token rejected", "🧱", "W1#123: 🧱 Fix", "claude-desktop", True),
]


def make_cf_dir(root):
    cf = os.path.join(root, "commonfabric")
    for repo in ("fbrc.social", "ci"):
        os.makedirs(os.path.join(cf, repo, "root"), exist_ok=True)
    return cf


def decide(message, title, entrypoint, extra_records=(), stop_hook_active=False):
    with tempfile.TemporaryDirectory() as directory:
        sessions_dir = os.path.join(directory, "sessions")
        os.mkdir(sessions_dir)
        for name, raw in extra_records:
            with open(os.path.join(sessions_dir, name), "w", encoding="utf-8") as handle:
                handle.write(raw)
        if entrypoint is not None:
            record = {"sessionId": SESSION_ID, "entrypoint": entrypoint, "updatedAt": 10}
            if title is not None:
                record["name"] = title.replace("\u200d", " ")
            with open(os.path.join(sessions_dir, "1.json"), "w", encoding="utf-8") as handle:
                json.dump(record, handle)
        env = dict(os.environ, CLAUDE_CONFIG_DIR=directory, COMMONFABRIC_DIR=make_cf_dir(directory))
        payload = {
            "hook_event_name": "Stop",
            "session_id": SESSION_ID,
            "last_assistant_message": message,
            "stop_hook_active": stop_hook_active,
        }
        result = subprocess.run(
            [sys.executable, HOOK],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            env=env,
        )
    if result.returncode != 0:
        return result.stderr or f"exit {result.returncode}"
    return json.loads(result.stdout) if result.stdout else None


def planner_line(content, step_index=1, truncated_fields=None):
    record = {"step_index": step_index, "type": "PLANNER_RESPONSE", "content": content}
    if truncated_fields is not None:
        record["truncated_fields"] = truncated_fields
    return json.dumps(record, ensure_ascii=False)


def decide_antigravity(
    records,
    *,
    worktree_links=True,
    db_row=None,
    corrupt_db=False,
    ls_response=None,
    ls_status=200,
    full_records=None,
    continuation_active=False,
    termination_reason="NO_TOOL_CALL",
    app_data_subdir="antigravity",
):
    if isinstance(records, str):
        records = [planner_line(records)]
    with tempfile.TemporaryDirectory() as directory:
        app_data = os.path.join(directory, app_data_subdir)
        logs_dir = os.path.join(app_data, "brain", SESSION_ID, ".system_generated", "logs")
        os.makedirs(logs_dir)
        transcript_path = os.path.join(logs_dir, "transcript.jsonl")
        if records is not None:
            with open(transcript_path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("\n".join(records) + "\n")
        if full_records is not None:
            with open(os.path.join(logs_dir, "transcript_full.jsonl"), "w", encoding="utf-8", newline="\n") as handle:
                handle.write("\n".join(full_records) + "\n")
        db_path = os.path.join(app_data, "conversation_summaries.db")
        if corrupt_db:
            with open(db_path, "wb") as handle:
                handle.write(b"not a sqlite database")
        elif db_row is not None:
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE conversation_summaries "
                "(conversation_id TEXT PRIMARY KEY, title TEXT, nesting_depth INTEGER)"
            )
            conn.execute(
                "INSERT INTO conversation_summaries VALUES (?, ?, ?)",
                (SESSION_ID, db_row[0], db_row[1]),
            )
            conn.commit()
            conn.close()

        env = dict(
            os.environ,
            ANTIGRAVITY_APP_DATA_DIR=app_data,
            COMMONFABRIC_DIR=make_cf_dir(directory),
        )
        env.pop("ANTIGRAVITY_LS_ADDRESS", None)
        env.pop("ANTIGRAVITY_CSRF_TOKEN", None)

        server = None
        thread = None
        if ls_response is not None or ls_status != 200:
            body_bytes = json.dumps(ls_response).encode("utf-8")

            class Handler(BaseHTTPRequestHandler):
                def do_POST(self):
                    self.rfile.read(int(self.headers.get("Content-Length", "0")))
                    self.send_response(ls_status)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body_bytes)

                def log_message(self, *_args):
                    pass

            server = HTTPServer(("127.0.0.1", 0), Handler)
            env["ANTIGRAVITY_LS_ADDRESS"] = f"127.0.0.1:{server.server_port}"
            env["ANTIGRAVITY_CSRF_TOKEN"] = "test-token"
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()

        cmd = [sys.executable, HOOK, *(["--worktree-links"] if worktree_links else [])]
        try:
            result = subprocess.run(
                cmd,
                input=json.dumps({
                    "hookEventName": "Stop",
                    "conversationId": SESSION_ID,
                    "transcriptPath": transcript_path,
                    "continuationActive": continuation_active,
                    "terminationReason": termination_reason,
                }),
                capture_output=True,
                text=True,
                env=env,
            )
        finally:
            if server is not None:
                server.shutdown()
                server.server_close()
                thread.join()

    if result.returncode != 0:
        return result.stderr or f"exit {result.returncode}"
    return json.loads(result.stdout) if result.stdout else None


def check_claude_cases():
    failed = False
    for description, footer, title, entrypoint, should_block in CASES:
        decision = decide(f"Done.{FOOTER % footer}", title, entrypoint)
        expected = {"decision": "block", "reason": hook.REMINDER} if should_block else None
        ok = decision == expected
        failed |= not ok
        verdict = "blocked" if should_block else "let through"
        print(f"{'ok  ' if ok else 'FAIL'}  {description}: {verdict if ok else decision}")

    extras = [
        ("empty message", decide("", "🧱 Fix", "claude-desktop"), None),
        ("both title and message omit emoji and share first word", decide("Fix is ready.", "Fix the thing", "claude-desktop"), {"decision": "block", "reason": hook.REMINDER}),
        ("trailing blank lines after footer", decide("Done.\n\n🧱 0x94  \n\n  \n", "🧱 Fix", "claude-desktop"), None),
        ("stop_hook_active skips block loop", decide("Done.\n\n🐤 0x94", "🧱 Fix", "claude-desktop", stop_hook_active=True), None),
        ("stale emoji earlier in message", decide("🧱 0x94\n\nAll set.", "🧱 Fix", "claude-desktop"), {"decision": "block", "reason": hook.REMINDER}),
        (
            "newest session record wins over string updatedAt and malformed JSON",
            decide(
                "Done.\n\n🐤 0x94",
                "🧱 Old",
                "claude-desktop",
                extra_records=(
                    ("bad.json", "{not json"),
                    ("list.json", "[1, 2]"),
                    ("str-ts.json", json.dumps({"sessionId": SESSION_ID, "entrypoint": "claude-desktop", "updatedAt": "bad", "name": "🧱 BadTs"})),
                    ("2.json", json.dumps({"sessionId": SESSION_ID, "entrypoint": "claude-desktop", "updatedAt": 99, "name": "🐤 Current"})),
                ),
            ),
            None,
        ),
    ]
    for description, actual, expected in extras:
        ok = actual == expected
        failed |= not ok
        print(f"{'ok  ' if ok else 'FAIL'}  {description}: {actual}")
    return failed


def cont(reason):
    return {"decision": "continue", "reason": reason}


def include_links(*wts):
    links = " ".join(f"[{wt}](review-worktree:{wt})" for wt in wts)
    return cont(f"Include {links} on your footer line. {hook.QUIET}")


def check_antigravity_cases():
    failed = False
    long_q = "?" + ("a" * 520)
    cases = [
        ("default hook without --worktree-links allows worktree title without link",
         decide_antigravity("Done.\n\n🐤 0x011C", worktree_links=False, db_row=("W1: 🐤 Ready", 0)), None),
        ("default hook without --worktree-links still checks title state",
         decide_antigravity("Done.\n\n🐤 0x011C", worktree_links=False, db_row=("W1: 🧱 Stale", 0)), cont(hook.REMINDER)),
        ("matching state and worktree link (SQLite URI with ?#%)",
         decide_antigravity("Done.\n\n🐤 0x011C [W1](review-worktree:W1)", db_row=("W1: 🐤 Ready", 0), app_data_subdir="agy?dir#1%2"), None),
        ("matching state with fire emoji in summary",
         decide_antigravity("Done.\n\n🧱 0x011C [W1](review-worktree:W1)", db_row=("W1: 🧱 🔥 Hotfix", 0)), None),
        ("Antigravity preserves ZWJ: space-separated title does not match joined footer",
         decide_antigravity("Done.\n\n👩‍💻 0x011C", worktree_links=False, db_row=("👩 💻 Fix", 0)), cont(hook.REMINDER)),
        ("mixed-case main worktree, aliases, and 2-letter dynamic repo canonicalize",
         decide_antigravity("Done.\n\n🐤 0x011C", db_row=("Infra, CI, Web, web-weaver, labs-W1, W1: 🐤 Red main", 0)),
         include_links("infra", "ci", "web-weaver", "W1")),
        ("mixed-case main worktree and aliases satisfied by canonical links",
         decide_antigravity(
             "Done.\n\n🐤 0x011C [infra](review-worktree:infra) [ci](review-worktree:ci) [web-weaver](review-worktree:web-weaver) [W1](review-worktree:W1)",
             db_row=("Infra, CI, Web, labs-W1: 🐤 Red main", 0),
         ), None),
        ("stale worktree-free title reminds about links for updated title",
         decide_antigravity("Done.\n\n🐤 0x011C", db_row=("⚙️ Starting", 0)), cont(hook.STALE_LINKS_REMINDER)),
        ("stale title does not re-nag when footer already has a link",
         decide_antigravity("Done.\n\n🐤 0x011C [W1](review-worktree:W1)", db_row=("⚙️ Starting", 0)), None),
        ("multiple worktrees, percent-encoded UTF-8, three slashes, escaped backslash before link",
         decide_antigravity(
             r"Done.\n\n🧱 0x011C \\[W1](review-worktree:W1) [ℂW1](review-worktree:%E2%84%82W1) ``unclosed [INFRA2](review-worktree:///INFRA2/) `code`".replace(r"\n", "\n"),
             db_row=("W1, #1234, ℂW1, INFRA2, W1: 🧱 Build", 0),
         ), None),
        ("unencoded/encoded authorities, overlong/control/malformed URLs, closed multi-backticks, and image rejected",
         decide_antigravity(
             f"Done.\n\n🐤 0x011C "
             f"[ωW0](review-worktree://ωW0) "
             f"[W1](review-worktree:%2f%2fW1) "
             f"[W2](review-worktree:W2{long_q}) "
             f"[W3](review-worktree:W3?\x03) "
             f"[W4](review-worktree:%ZZ) "
             f"[W5](review-worktree:%FF) "
             f"[W6](review-worktree:W6%20x) "
             r"``[W7](review-worktree:W7)`` "
             r"\\`[W8](review-worktree:W8)` "
             r"\[W9](review-worktree:W9) "
             f"![WA](review-worktree:WA) "
             f"[wrong](review-worktree:WB)",
             db_row=("ωW0, W1, W2, W3, W4, W5, W6, W7, W8, W9, WA, WB: 🐤 Ready", 0),
         ), include_links("ωW0", "W1", "W2", "W3", "W4", "W5", "W6", "W7", "W8", "W9", "WA", "WB")),
        ("PR-only title needs no worktree link",
         decide_antigravity("Done.\n\n🐤 0x011C", db_row=("#9876: 🐤 Babysit PR", 0)), None),
        ("link earlier in body does not satisfy footer line",
         decide_antigravity("See [W1](review-worktree:W1).\n\n🐤 0x011C", db_row=("W1: 🐤 Ready", 0)), include_links("W1")),
        ("truncated content recovered from transcript_full.jsonl with bare CR and U+2028",
         decide_antigravity(
             ['{"step_index": 0, "type": "USER_INPUT", "content": "line\\rwith\\u2028sep"}',
              planner_line("Long body...\n<truncated>", step_index=2, truncated_fields=["content"])],
             full_records=['{"step_index": 0, "type": "USER_INPUT", "content": "line\\rwith\\u2028sep"}',
                           planner_line("Long body...\n\n🐤 0x011C [W1](review-worktree:W1)", step_index=2)],
             db_row=("W1: 🐤 Ready", 0),
         ), None),
        ("truncated content with missing, malformed, or mismatched transcript_full.jsonl skips cleanly",
         (
             decide_antigravity(
                 [planner_line("Middle of reply", step_index=2, truncated_fields=["content"])],
                 db_row=("W1: 🐤 Ready", 0),
             ),
             decide_antigravity(
                 [planner_line("Middle of reply", step_index=2, truncated_fields=["content"])],
                 full_records=["{corrupt json"],
                 db_row=("W1: 🐤 Ready", 0),
             ),
             decide_antigravity(
                 [planner_line("Middle of reply", step_index=2, truncated_fields=["content"])],
                 full_records=[planner_line("Wrong step.\n\n🐤 0x011C", step_index=99)],
                 db_row=("W1: 🐤 Ready", 0),
             ),
         ), (None, None, None)),
        ("trailing USER or SYSTEM_MESSAGE step does not scan back, while empty step after text in same turn finds text",
         (
             decide_antigravity(
                 [planner_line("Old turn.\n\n🧱 0x011C", step_index=1),
                  '{"step_index": 2, "source": "USER", "type": "USER_INPUT", "content": "next"}'],
                 db_row=("W1: 🐤 Ready", 0),
             ),
             decide_antigravity(
                 [planner_line("Old turn.\n\n🧱 0x011C", step_index=1),
                  '{"step_index": 2, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "content": "wake"}'],
                 db_row=("W1: 🐤 Ready", 0),
             ),
             decide_antigravity(
                 ['{"step_index": 1, "source": "USER", "type": "USER_INPUT", "content": "go"}',
                  planner_line("Reply.\n\n🐤 0x011C [W1](review-worktree:W1)", step_index=2),
                  planner_line("", step_index=3)],
                 db_row=("W1: 🐤 Ready", 0),
             ),
             decide_antigravity(
                 ['{"type": "OTHER"}',
                  '{not valid json with "PLANNER_RESPONSE"',
                  '["PLANNER_RESPONSE"]',
                  '{"type": "OTHER", "note": "PLANNER_RESPONSE"}'],
                 db_row=("W1: 🐤 Ready", 0),
             ),
         ), (None, None, None, None)),
        ("ConversationService annotations.title wins over stale SQLite",
         decide_antigravity("Done.\n\n🐤 0x011C [W1](review-worktree:W1)",
                            db_row=("🧱 Stale", 0),
                            ls_response={"annotations": {"title": "W1: 🐤 Fresh"}, "metadata": {}}), None),
        ("ConversationService state.summary fallback used when annotations.title absent",
         decide_antigravity("Done.\n\n🐤 0x011C [W1](review-worktree:W1)",
                            ls_response={"annotations": {}, "state": {"summary": "W1: 🐤 Summary"}}), None),
        ("ConversationService parentConversationId skips subagent",
         decide_antigravity("Done.\n\n🐤 0x011C",
                            ls_response={"annotations": {"title": "W1: 🧱 Sub"}, "metadata": {"parentConversationId": "p"}}), None),
        ("ConversationService HTTP 500 falls back to SQLite",
         decide_antigravity("Done.\n\n🐤 0x011C [W1](review-worktree:W1)",
                            db_row=("W1: 🐤 Ready", 0), ls_response={"err": 1}, ls_status=500), None),
        ("ConversationService JSON null falls back to SQLite",
         decide_antigravity("Done.\n\n🐤 0x011C [W1](review-worktree:W1)",
                            db_row=("W1: 🐤 Ready", 0), ls_response=None, ls_status=200), None),
        ("missing transcript, corrupt SQLite, continuationActive, error termination, and SQLite subagent skip",
         (
             decide_antigravity(None, db_row=("W1: 🧱 Stale", 0)),
             decide_antigravity("Done.\n\n🐤 0x011C", corrupt_db=True),
             decide_antigravity("Done.\n\n🐤 0x011C", db_row=("W1: 🧱 Stale", 0), continuation_active=True),
             decide_antigravity("Done.\n\n🐤 0x011C", db_row=("W1: 🧱 Stale", 0), termination_reason="ERROR"),
             decide_antigravity("Done.\n\n🐤 0x011C", db_row=("W1: 🧱 Sub", 1)),
         ), (None, None, None, None, None)),
    ]
    for description, actual, expected in cases:
        ok = actual == expected
        failed |= not ok
        print(f"{'ok  ' if ok else 'FAIL'}  {description}: {actual}")
    return failed


def check_direct_contracts():
    failed = False

    def verify(desc, ok, detail=""):
        nonlocal failed
        failed |= not ok
        print(f"{'ok  ' if ok else 'FAIL'}  {desc}{': ' + str(detail) if detail else ''}")

    verify(
        "empty IDs and paths return None and title_has_state wakes CLI titles",
        hook.claude_title("") is None
        and hook.last_antigravity_message("") is None
        and hook.antigravity_title("") is None
        and hook.footer_state("") is None
        and hook.title_has_state("🧱 Fix", "🧱") is True
        and hook.title_has_state("d0: 🪫 Wait", "🪫") is True
        and hook.title_has_state("scratch: 🪫 Wait", "🪫") is True,
    )

    bad_flag = subprocess.run([sys.executable, HOOK, "--bogus"], capture_output=True, text=True)
    verify("unknown CLI flag exits non-zero with usage", bad_flag.returncode != 0 and "usage:" in bad_flag.stderr)

    with unittest.mock.patch.object(sys, "argv", [HOOK]), unittest.mock.patch.object(sys, "stdin", io.StringIO("[]")):
        try:
            hook.main()
            raised = False
        except ValueError:
            raised = True
    verify("non-object JSON on stdin raises ValueError", raised)

    out = io.StringIO()
    with unittest.mock.patch.object(sys, "argv", [HOOK]), \
         unittest.mock.patch.object(sys, "stdin", io.StringIO('{"hookEventName": "PreToolUse"}')), \
         unittest.mock.patch.object(sys, "stdout", out):
        hook.main()
    verify("non-Stop event produces no output", out.getvalue() == "")

    out2 = io.StringIO()
    with unittest.mock.patch.object(sys, "argv", [HOOK, "--worktree-links"]), \
         unittest.mock.patch.object(sys, "stdin", io.StringIO('{"hook_event_name": "Stop", "last_assistant_message": "Done.\\n\\n🐤 0x94"}')), \
         unittest.mock.patch.object(sys, "stdout", out2):
        hook.main()
    verify("--worktree-links ignores Claude payloads", out2.getvalue() == "")

    return failed


if __name__ == "__main__":
    c_fail = check_claude_cases()
    a_fail = check_antigravity_cases()
    d_fail = check_direct_contracts()
    sys.exit(1 if (c_fail or a_fail or d_fail) else 0)
