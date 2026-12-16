#!/usr/bin/env python3
"""Stop hook that keeps the session title's state emoji in step with the
footer line.

Supports both Claude Code (snake_case payloads, reading ~/.claude/sessions)
and Antigravity (camelCase payloads, reading the last PLANNER_RESPONSE from
transcriptPath and the title from ConversationService or
conversation_summaries.db).

The last line of the last assistant message is the footer line, and its
state emoji is everything on that line before the first space. The session
title takes the form "WORKTREES: STATE SUMMARY", or "STATE SUMMARY" when no
worktree is in play. When the two state emoji differ, the hook blocks the
stop (or asks Antigravity to continue) and tells the agent to update its
title.
"""

from contextlib import closing
import glob
import json
import os
import re
import sqlite3
import sys
import urllib.error
import urllib.request

CLAUDE_DIR = os.environ.get("CLAUDE_CONFIG_DIR",
                            os.path.expanduser("~/.claude"))
ANTIGRAVITY_DIR = os.environ.get(
    "ANTIGRAVITY_APP_DATA_DIR",
    os.path.expanduser("~/.gemini/antigravity"),
)

# The list of worktrees that opens a title, with its colon. Worktree
# identifiers are letters, digits, hyphens, and dots, where letters include
# non-ASCII ones such as "ω" and "ℂ", so a list never contains an emoji.
TITLE_WORKTREES = re.compile(r"(?:[\w\s,#.-]*:\s*)?")

# The variation selector that asks for an emoji to be drawn in color. Some
# emoji are written both with it and without it.
VARIATION_SELECTOR = "\ufe0f"

# The zero-width joiner that joins emoji such as "👩", "❤️", and "👩" into
# one. The session records under ~/.claude store it as a space.
JOINER = "\u200d"

REMINDER = "Update your session title. Do not tell the user you are doing this."


def normalized(text):
    return text.replace(VARIATION_SELECTOR, "").replace(JOINER, " ")


def footer_state(message):
    """The state emoji of the footer line of a message, or None when the
    message has no text."""
    lines = [line.strip() for line in (message or "").splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return None
    return lines[-1].split(" ", 1)[0]


def title_has_state(title, state):
    """Whether a title's state emoji is the given one.

    Joiners read as spaces on both sides, so a joined emoji is compared as
    the words it is made of.
    """
    title = title or ""
    rest = normalized(title[TITLE_WORKTREES.match(title).end():])
    return (rest + " ").startswith(normalized(state) + " ")


def session_records(claude_dir=CLAUDE_DIR):
    """The records the harness keeps for sessions, each with the name of its
    file without ".json", which is the session's process ID. A record that
    cannot be read is skipped."""
    for path in glob.glob(os.path.join(claude_dir, "sessions", "*.json")):
        try:
            with open(path, encoding="utf-8") as handle:
                record = json.load(handle)
        except (OSError, ValueError):
            continue
        if isinstance(record, dict):
            yield os.path.basename(path)[:-len(".json")], record


def session_record(session_id):
    """The newest record the harness keeps for a session, or None."""
    return max((record for _, record in session_records()
                if record.get("sessionId") == session_id),
               key=lambda record: record.get("updatedAt") or 0, default=None)


def last_antigravity_message(transcript_path):
    """The text of the last assistant reply in an Antigravity transcript.jsonl,
    or None when the file cannot be read or holds no assistant reply."""
    if not transcript_path or not os.path.isfile(transcript_path):
        return None
    last = None
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"PLANNER_RESPONSE"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if record.get("type") != "PLANNER_RESPONSE":
                    continue
                content = record.get("content")
                if isinstance(content, str) and content.strip():
                    last = content
    except OSError:
        return None
    return last


def antigravity_title(conversation_id, app_data_dir=None):
    """(title, is_subagent) for an Antigravity conversation, or (None, False)
    when the conversation cannot be read."""
    if not conversation_id:
        return None, False
    address = os.environ.get("ANTIGRAVITY_LS_ADDRESS")
    token = os.environ.get("ANTIGRAVITY_CSRF_TOKEN")
    if address and token:
        url = "http://%s/product.v1.ConversationService/GetConversation" % address
        request = urllib.request.Request(
            url,
            data=json.dumps({"conversationId": conversation_id}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-antigravity-csrf-token": token,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=3) as response:
                data = json.loads(response.read().decode("utf-8"))
            metadata = data.get("metadata") or {}
            if metadata.get("parentConversationId"):
                return None, True
            annotations = data.get("annotations") or {}
            state = data.get("state") or {}
            return annotations.get("title") or state.get("summary") or "", False
        except (urllib.error.URLError, OSError, ValueError):
            pass

    base = app_data_dir or os.environ.get("ANTIGRAVITY_APP_DATA_DIR") or ANTIGRAVITY_DIR
    db_path = os.path.join(base, "conversation_summaries.db")
    if not os.path.isfile(db_path):
        return None, False
    try:
        with closing(sqlite3.connect("file:%s?mode=ro" % db_path, uri=True)) as db:
            row = db.execute(
                "SELECT title, nesting_depth FROM conversation_summaries "
                "WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
    except sqlite3.Error:
        return None, False
    if not row:
        return None, False
    if row[1]:
        return None, True
    return row[0] or "", False


def main():
    payload = json.load(sys.stdin)
    if "hookEventName" in payload:
        if payload.get("continuationActive"):
            return
        reason = payload.get("terminationReason")
        if reason and reason != "NO_TOOL_CALL":
            return
        footer = footer_state(last_antigravity_message(payload.get("transcriptPath")))
        if footer is None:
            return
        title, is_subagent = antigravity_title(payload.get("conversationId"))
        if is_subagent or title is None:
            return
        if not title_has_state(title, footer):
            json.dump({"decision": "continue", "reason": REMINDER}, sys.stdout)
        return

    footer = footer_state(payload.get("last_assistant_message"))
    if footer is None:
        return
    record = session_record(payload.get("session_id"))
    if not record or record.get("entrypoint") != "claude-desktop":
        return
    if not title_has_state(record.get("name"), footer):
        json.dump({"decision": "block", "reason": REMINDER}, sys.stdout)


if __name__ == "__main__":
    main()
