#!/usr/bin/env python3
"""Stop hook that keeps the session title's state emoji in step with the
footer line. With --worktree-links (invoked by the review-worktree plugin),
checks instead that Antigravity footers link each worktree in the session
title as [WORKTREE](review-worktree:WORKTREE).

Supports Claude Code (snake_case payloads, reading ~/.claude/sessions) and
Antigravity (camelCase payloads, reading the last PLANNER_RESPONSE from
transcriptPath and the title from ConversationService or
conversation_summaries.db).
"""

from contextlib import closing
import http.client
import itertools
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import urllib.parse
import urllib.request

VARIATION_SELECTOR = "\ufe0f"
JOINER = "\u200d"
MAX_REVIEW_URL_LENGTH = 512

_PICTO = (
    r"[\u00a9\u00ae\u203c\u2049\u2122\u2139\u2194-\u21aa\u231a-\u23fa"
    r"\u24c2\u25aa-\u25fe\u2600-\u27bf\u2934\u2935\u2b00-\u2bff\u3030"
    r"\u303d\u3297\u3299\U0001f000-\U0001f1e5\U0001f200-\U0001faff]"
)
_EMOJI = re.compile(
    rf"(?:[\U0001f1e6-\U0001f1ff]{{2}}|\U0001f3f4[\U000e0020-\U000e007e]+\U000e007f"
    rf"|[#*0-9]\u20e3|{_PICTO}(?:[\U0001f3fb-\U0001f3ff]|\u200d{_PICTO})*)"
)

_ZWJ_PAIRS = {
    "\u26d3": {"\U0001f4a5"},
    "\u2764": {"\U0001f525", "\U0001fa79"},
    "\U0001f344": {"\U0001f7eb"},
    "\U0001f34b": {"\U0001f7e9"},
    "\U0001f3f3": {"\U0001f308", "\u26a7"},
    "\U0001f3f4": {"\u2620"},
    "\U0001f408": {"\u2b1b"},
    "\U0001f415": {"\U0001f9ba"},
    "\U0001f426": {"\u2b1b", "\U0001f525"},
    "\U0001f43b": {"\u2744"},
    "\U0001f441": {"\U0001f5e8"},
    "\U0001f62e": {"\U0001f4a8"},
    "\U0001f635": {"\U0001f4ab"},
    "\U0001f636": {"\U0001f32b"},
    "\U0001f642": {"\u2194", "\u2195"},
}
_PERSON_RE = re.compile(
    r"[\U0001f385\U0001f3c2-\U0001f3c4\U0001f3c7\U0001f3ca-\U0001f3cc"
    r"\U0001f466-\U0001f478\U0001f47c\U0001f481-\U0001f487\U0001f574"
    r"\U0001f575\U0001f57a\U0001f645-\U0001f647\U0001f64b-\U0001f64f"
    r"\U0001f6a3\U0001f6b4-\U0001f6b6\U0001f926\U0001f930-\U0001f93e"
    r"\U0001f9b8\U0001f9b9\U0001f9cd-\U0001f9df\U0001fac3-\U0001fac5]"
    r"[\U0001f3fb-\U0001f3ff]?\Z"
)
_FAMILY_MEMBER_RE = re.compile(r"[\U0001f466-\U0001f469\U0001f476\U0001f9d1][\U0001f3fb-\U0001f3ff]?\Z")
_PERSON_SECOND_RE = re.compile(
    r"[\u2640\u2642\u2695\u2696\u2708\u27a1\U0001f33e\U0001f373"
    r"\U0001f37c\U0001f384\U0001f393\U0001f3a4\U0001f3a8\U0001f3eb"
    r"\U0001f3ed\U0001f430\U0001f466-\U0001f469\U0001f476\U0001f4bb"
    r"\U0001f4bc\U0001f527\U0001f52c\U0001f680\U0001f692\U0001f91d"
    r"\U0001f9af\U0001f9bc\U0001f9bd\U0001f9d1]"
    r"[\U0001f3fb-\U0001f3ff]?\Z"
)

_CODE = r"(?!0)[0-9A-Z]{1,2}"
_PREFIXED_WORKTREE = re.compile(rf"(?:{_CODE}|(?:ℂ|ω|INFRA|deno|cliffy){_CODE})\Z")
_HYPHEN_WORKTREE = re.compile(rf"([a-z0-9][a-z0-9._-]*)-({_CODE})\Z")
_REPO_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
_CF_MULTI_REPOS = {
    "cfs": "cfs",
    "commonfabric-weaver": "weaver",
    "infra": "infra",
    "labs": "labs",
    "specs": "specs",
    "weaver": "weaver",
    "web": "web-weaver",
    "web-weaver": "web-weaver",
}
_HYPHEN_MARKS = {
    "cfs": "ℂ",
    "commonfabric-weaver": "ω",
    "infra": "INFRA",
    "labs": "",
    "weaver": "ω",
    "web": "web-",
    "web-weaver": "web-",
}
_BARE_REPOS = {
    **_CF_MULTI_REPOS,
    "cliffy": "cliffy",
    "contraptions": "contraptions",
    "deno": "deno",
    "dogfood": "dogfood",
    "fishfood": "fishfood",
    "settings": "settings",
    "usable-git": "usable-git",
}
_PR_NUMBER = re.compile(r"#\d+\Z")
_BAD_PERCENT = re.compile(r"%(?![0-9A-Fa-f]{2})")
_DISALLOWED_URL_CHARS = re.compile(r"[\x00-\x20\x7f-\x9f\ufeff\s]")
_REVIEW_LINK = re.compile(
    r"(?<!!)\[([^\[\]\n]+)\]\(review-worktree:([^)\s]+)\)",
    re.IGNORECASE,
)

QUIET = "Do not tell the user you are doing this."
REMINDER = f"Update your session title. {QUIET}"
STALE_LINKS_REMINDER = (
    "Include a [WORKTREE](review-worktree:WORKTREE) link on your footer line "
    f"for each worktree in your updated session title, if any. {QUIET}"
)


def _is_cf_repo(name):
    base = os.environ.get("COMMONFABRIC_DIR") or os.path.expanduser("~/dev/commonfabric")
    repo_dir = Path(base) / name
    return (repo_dir / "root").is_dir() and not repo_dir.is_symlink()


def _canonical_worktree(item):
    """Canonical worktree token for ITEM, or None when ITEM is not a valid
    worktree identifier."""
    low = item.lower()
    if low in _BARE_REPOS:
        return _BARE_REPOS[low]
    if _REPO_NAME.fullmatch(item) and _is_cf_repo(low):
        return low
    if _PREFIXED_WORKTREE.fullmatch(item):
        return item
    hyphen = _HYPHEN_WORKTREE.fullmatch(item)
    if hyphen:
        repo_prefix, code = hyphen.group(1), hyphen.group(2)
        if repo_prefix in _HYPHEN_MARKS:
            return f"{_HYPHEN_MARKS[repo_prefix]}{code}"
        if repo_prefix in _CF_MULTI_REPOS or _is_cf_repo(repo_prefix):
            return f"{repo_prefix}-{code}"
    return None


def footer_line(message):
    """The last non-blank line of a message, stripped of outer whitespace, or
    None when the message has no text."""
    text = (message or "").strip()
    return text.splitlines()[-1].strip() if text else None


def footer_state(message):
    """The state emoji of the footer line of a message, or None when the
    message has no text."""
    line = footer_line(message)
    return line.split(None, 1)[0] if line else None


def _title_rest(title):
    """The portion of TITLE beginning at its leading state emoji (with U+FE0F
    stripped), or "" when TITLE has no leading state emoji."""
    raw = (title or "").lstrip()
    plain = raw.replace(VARIATION_SELECTOR, "")
    if _EMOJI.match(plain):
        return plain
    if ":" not in raw:
        return ""
    prefix, after = raw.split(":", 1)
    if not after[:1].isspace() or _EMOJI.search(prefix.replace(VARIATION_SELECTOR, "")):
        return ""
    rest = after.replace(VARIATION_SELECTOR, "").lstrip()
    return rest if _EMOJI.match(rest) else ""


def split_title(title):
    """(worktrees, rest) for a valid session title, with U+FE0F stripped from
    rest, or ([], "") when TITLE has no leading state emoji or carries an
    invalid worktree prefix. Pull-request tokens (#NNNN) are allowed in the
    prefix and excluded from worktrees."""
    raw = (title or "").lstrip()
    plain = raw.replace(VARIATION_SELECTOR, "")
    if _EMOJI.match(plain):
        return [], plain
    rest = _title_rest(raw)
    if not rest:
        return [], ""
    prefix, _ = raw.split(":", 1)
    worktrees = []
    for part in prefix.split(","):
        item = part.strip()
        if not item:
            return [], ""
        if _PR_NUMBER.fullmatch(item):
            continue
        wt = _canonical_worktree(item)
        if not wt:
            return [], ""
        if wt not in worktrees:
            worktrees.append(wt)
    return worktrees, rest


def _continues_zwj(parts, tail_tokens):
    next_token = tail_tokens[0] if tail_tokens else ""
    if not next_token:
        return False
    if len(parts) == 1:
        if next_token in _ZWJ_PAIRS.get(parts[0], ()):
            return True
        if _PERSON_RE.match(parts[0]):
            if _PERSON_SECOND_RE.match(next_token):
                return True
            if next_token == "\u2764" and len(tail_tokens) > 1 and (
                tail_tokens[1] == "\U0001f48b" or _FAMILY_MEMBER_RE.match(tail_tokens[1])
            ):
                return True
        return False
    return bool(
        all(_FAMILY_MEMBER_RE.match(p) for p in parts)
        and _FAMILY_MEMBER_RE.match(next_token)
    )


def title_has_state(title, state, space_joiners=True):
    """Whether a title's state emoji matches STATE."""
    return _rest_has_state(_title_rest(title), state, space_joiners=space_joiners)


def _rest_has_state(rest, state, space_joiners=True):
    state_plain = (state or "").replace(VARIATION_SELECTOR, "")
    if not rest or not _EMOJI.fullmatch(state_plain):
        return False
    lead = _EMOJI.match(rest)
    if not space_joiners or JOINER in rest:
        token = rest.split(None, 1)[0]
        if token.startswith("📚("):
            token = "📚"
        return token == state_plain
    normalized = (lead.group(0) + " " + rest[lead.end():]) if rest.startswith("📚(") else rest
    parts = state_plain.split(JOINER)
    tokens = normalized.split()
    if tokens[: len(parts)] != parts:
        return False
    return not _continues_zwj(parts, tokens[len(parts) :])


def _strip_code_spans(line):
    """Replaces CommonMark inline code spans and backslash-escaped punctuation
    on LINE with spaces so link scanning sees only live Markdown links."""
    out = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "\\" and i + 1 < n:
            nxt = line[i + 1]
            if nxt == "\\":
                out.append("\\\\")
                i += 2
                continue
            if nxt in ("`", "[", "]", "!", "(", ")"):
                out.append(" ")
                i += 2
                continue
        if ch == "`":
            run = 1
            while i + run < n and line[i + run] == "`":
                run += 1
            j = i + run
            closed = False
            while j < n:
                if line[j] == "`":
                    k = 1
                    while j + k < n and line[j + k] == "`":
                        k += 1
                    if k == run:
                        out.append(" ")
                        i = j + k
                        closed = True
                        break
                    j += k
                else:
                    j += 1
            if not closed:
                out.append("`" * run)
                i += run
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def footer_worktree_targets(line):
    """Canonical worktree identifiers linked as [WORKTREE](review-worktree:WORKTREE)
    outside inline code spans on LINE."""
    cleaned = _strip_code_spans(line or "")
    targets = set()
    for label, rhs in _REVIEW_LINK.findall(cleaned):
        if len("review-worktree:") + len(rhs) > MAX_REVIEW_URL_LENGTH:
            continue
        if _DISALLOWED_URL_CHARS.search(rhs):
            continue
        raw_path = rhs.split("#", 1)[0].split("?", 1)[0]
        if raw_path.startswith("//") and not raw_path.startswith("///"):
            continue
        stripped_raw = raw_path[3:] if raw_path.startswith("///") else raw_path
        trimmed_raw = stripped_raw[:-1] if stripped_raw.endswith("/") else stripped_raw
        if not trimmed_raw or trimmed_raw.startswith("/") or trimmed_raw.endswith("/"):
            continue
        if _BAD_PERCENT.search(trimmed_raw):
            continue
        try:
            target = urllib.parse.unquote(trimmed_raw, errors="strict")
        except UnicodeDecodeError:
            continue
        if (
            not target
            or target in (".", "..")
            or "/" in target
            or _DISALLOWED_URL_CHARS.search(target)
            or label != target
        ):
            continue
        targets.add(_canonical_worktree(target) or target)
    return targets


def session_records(claude_dir=None):
    """The records the harness keeps for sessions, each with the name of its
    file without ".json", which is the session's process ID. A record that
    cannot be read is skipped."""
    root = (
        claude_dir
        if claude_dir is not None
        else (os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
    )
    for path in Path(root, "sessions").glob("*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(record, dict):
            yield path.stem, record


def claude_title(session_id):
    """The title of a Claude Desktop session, or None when the session is
    absent or not running in the desktop app."""
    if not session_id:
        return None
    records = (r for _, r in session_records() if r.get("sessionId") == session_id)
    record = max(
        records,
        key=lambda r: r["updatedAt"] if isinstance(r.get("updatedAt"), (int, float)) else 0,
        default={},
    )
    if record.get("entrypoint") != "claude-desktop":
        return None
    name = record.get("name")
    return name if isinstance(name, str) else ""


def last_antigravity_message(transcript_path):
    """The text of the last assistant reply in the current turn of an
    Antigravity transcript.jsonl, reading transcript_full.jsonl when content
    was truncated, or None when the file cannot be read or the current turn
    produced no assistant text."""
    if not isinstance(transcript_path, str) or not transcript_path:
        return None
    try:
        with Path(transcript_path).open(encoding="utf-8", errors="replace", newline="\n") as handle:
            lines = handle.readlines()
    except OSError:
        return None
    for index in range(len(lines) - 1, -1, -1):
        line = lines[index]
        if (
            '"PLANNER_RESPONSE"' not in line
            and '"USER"' not in line
            and '"SYSTEM_MESSAGE"' not in line
        ):
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        if record.get("source") == "USER" or record.get("type") == "SYSTEM_MESSAGE":
            return None
        if record.get("type") != "PLANNER_RESPONSE":
            continue
        content = record.get("content")
        truncated = record.get("truncated_fields")
        if isinstance(truncated, list) and "content" in truncated:
            full_path = Path(transcript_path).with_name("transcript_full.jsonl")
            try:
                with full_path.open(encoding="utf-8", errors="replace", newline="\n") as full_handle:
                    full_line = next(itertools.islice(full_handle, index, index + 1), None)
                full_record = json.loads(full_line) if full_line else None
            except (OSError, ValueError):
                return None
            if (
                not isinstance(full_record, dict)
                or full_record.get("type") != "PLANNER_RESPONSE"
                or full_record.get("step_index") != record.get("step_index")
            ):
                return None
            content = full_record.get("content")
        if isinstance(content, str) and content.strip():
            return content
    return None


def antigravity_title(conversation_id):
    """The title of a top-level Antigravity conversation, or None when the
    conversation is a subagent or cannot be read."""
    if not isinstance(conversation_id, str) or not conversation_id:
        return None
    address = os.environ.get("ANTIGRAVITY_LS_ADDRESS")
    token = os.environ.get("ANTIGRAVITY_CSRF_TOKEN")
    if address and token:
        request = urllib.request.Request(
            f"http://{address}/product.v1.ConversationService/GetConversation",
            data=json.dumps({"conversationId": conversation_id}).encode(),
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-antigravity-csrf-token": token,
            },
        )
        try:
            with urllib.request.urlopen(request) as response:
                data = json.load(response)
            if (data.get("metadata") or {}).get("parentConversationId"):
                return None
            found = (
                (data.get("annotations") or {}).get("title")
                or (data.get("state") or {}).get("summary")
            )
            return found if isinstance(found, str) else ""
        except (OSError, ValueError, AttributeError, http.client.HTTPException):
            pass

    base = os.environ.get("ANTIGRAVITY_APP_DATA_DIR") or os.path.expanduser(
        "~/.gemini/antigravity"
    )
    uri = "file:%s?mode=ro" % urllib.parse.quote(
        f"{base}/conversation_summaries.db", safe="/"
    )
    try:
        with closing(sqlite3.connect(uri, uri=True)) as db:
            row = db.execute(
                "SELECT title, nesting_depth FROM conversation_summaries "
                "WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
    except sqlite3.Error:
        return None
    if not row or row[1]:
        return None
    return row[0] if isinstance(row[0], str) else ""


def main():
    check_links = False
    if sys.argv[1:] == ["--worktree-links"]:
        check_links = True
    elif sys.argv[1:]:
        sys.exit("usage: stop-title-state.py [--worktree-links]")

    payload = json.load(sys.stdin)
    if not isinstance(payload, dict):
        raise ValueError("Stop hook expected a JSON object on stdin")

    antigravity = "hookEventName" in payload
    event = payload.get("hookEventName") if antigravity else payload.get("hook_event_name")
    if event not in (None, "Stop"):
        return
    if antigravity:
        if payload.get("continuationActive") or payload.get(
            "terminationReason"
        ) not in (None, "", "NO_TOOL_CALL"):
            return
        message = last_antigravity_message(payload.get("transcriptPath"))
    else:
        if check_links or payload.get("stop_hook_active"):
            return
        msg = payload.get("last_assistant_message")
        message = msg if isinstance(msg, str) else None

    line = footer_line(message)
    if not line:
        return
    title = (
        antigravity_title(payload.get("conversationId"))
        if antigravity
        else claude_title(payload.get("session_id"))
    )
    if title is None:
        return

    worktrees, rest = split_title(title)
    state_ok = _rest_has_state(rest, line.split(None, 1)[0], space_joiners=not antigravity)
    if check_links:
        present = footer_worktree_targets(line)
        if not state_ok:
            if present:
                return
            reason = STALE_LINKS_REMINDER
        else:
            missing = [wt for wt in worktrees if wt not in present]
            if not missing:
                return
            links = " ".join(f"[{wt}](review-worktree:{wt})" for wt in missing)
            reason = f"Include {links} on your footer line. {QUIET}"
    else:
        if state_ok:
            return
        reason = REMINDER

    json.dump(
        {"decision": "continue" if antigravity else "block", "reason": reason},
        sys.stdout,
        ensure_ascii=False,
    )


if __name__ == "__main__":
    main()
