#!/usr/bin/env python3
"""PreToolUse gate for spawning sessions.

Reads the hook payload on stdin and writes a PreToolUse decision on stdout. A
start_session call is allowed when the session prompt opens by naming the
worktree the new session is to work in, the new session's title is a session
title whose list of worktrees includes that worktree, and every worktree in that
list passes the checks below. Two calls carry no prompt. One is an offer, which
asks the user before any brief is written; it is allowed when every worktree its
title names passes the checks. The other starts a proposal by its ID alone, and
is allowed when every worktree its card's title names passes the checks other
than the one for cards. The call that sends the brief for an accepted offer
names the offer by its ID and carries no title. By then the app has opened the
offer's session under the offer's title. While that session waits for its brief,
it does not count as holding the worktree, cards do not count either, and the
brief must name a worktree that the session's title names, when it names any
besides main worktrees. Every other call is denied, and the denial names the file that holds the
session-spawning instructions.
"""

import functools
import glob
import json
import math
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.parse
from collections import namedtuple
from contextlib import closing

HOME = os.path.expanduser("~")
DEV = os.path.join(HOME, "dev")
CLAUDE_DIR = os.path.join(HOME, ".claude")
COMMONFABRIC = os.path.join(DEV, "commonfabric")
CODEX_STATE = os.path.join(HOME, ".codex", "state_*.sqlite")
ANTIGRAVITY_STATE = os.path.join(
    HOME, ".gemini", "antigravity", "conversation_summaries.db"
)
# Where the desktop app keeps its record of each session, as
# <account>/<org>/local_<id>.json.
APP_SESSIONS = os.path.join(HOME, "Library", "Application Support", "Claude",
                            "claude-code-sessions")
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"

# A session that can hold a worktree: its ID, working directory, title, a
# description of what kind of session it is, and, for a desktop app session,
# the app's ID for it.
Session = namedtuple("Session", "id cwd title description host")

# A card on which a session proposes a new session and which awaits the user's
# answer: its ID, the title and prompt of the new session, and the app's ID for
# the proposing session and that session's title.
Card = namedtuple("Card", "id title prompt host proposer")

# A worktree code: one or two letters or digits, read as a base 36 number.
CODE = r"[0-9A-Za-z]{1,2}"

# The directory of a repository's main worktree, beside its other worktrees,
# which stands in place of a code in the name of that worktree. Its identifier
# is the repository's name. Sessions only read a main worktree, so any number
# of them can use it at once.
MAIN = "root"

# A family of worktrees: the directory whose entries are the worktrees; the
# words that name the family in a first line of the form "Use REPO XX", of
# which the first is the identifier of the main worktree; the pattern that
# comes before the code in a worktree identifier, as in "ωU3", whose first
# alternative is how the gate writes it; and the pattern the code matches. A
# directory with a single copy has no words, no main worktree, and its name for
# its code with nothing before it, so its identifier is its name.
Family = namedtuple("Family", "parent names mark code")

# Common Fabric repositories whose worktrees have a name other than the
# repository's, or an identifier other than "REPO-XX": the repository, the
# name the gate gives its worktrees, the names it goes by besides its own, and
# the pattern before the code in its identifiers.
COMMONFABRIC_REPOSITORIES = {
    "labs": ("labs", (), ""),
    "cfs": ("cfs", (), "ℂ"),
    "weaver": ("weaver", ("commonfabric-weaver",), "ω"),
    "infra": ("infra", (), "INFRA"),
    "web-weaver": ("web", ("web",), "web-"),
}

# Other repositories with worktrees: the name the gate gives their
# worktrees, which is also the mark before the code in their identifiers,
# and the directory under ~/dev that holds them.
OTHER_REPOSITORIES = {"deno": "denoland", "cliffy": "cliffy"}

# Directories with a single copy, by name, and the directory that holds each:
# repositories, and the dogfood and fishfood instances, each of which is a
# directory of clones.
SINGLE_COPIES = {"contraptions": DEV, "settings": DEV, "usable-git": DEV,
                 "dogfood": COMMONFABRIC, "fishfood": COMMONFABRIC}


@functools.cache
def families():
    """Every family of worktrees, by the name the gate gives it.

    Every directory under ~/dev/commonfabric that has a main worktree
    called "root" is a Common Fabric repository. A symbolic link there, such
    as one from a repository's former name, is another name for the
    repository it leads to, not a repository of its own.
    """
    listed = []
    roots = glob.glob(os.path.join(COMMONFABRIC, "*", "root"))
    repositories = {os.path.basename(os.path.dirname(root)) for root in roots
                    if not os.path.islink(os.path.dirname(root))}
    for directory in sorted(repositories):
        kind, others, mark = COMMONFABRIC_REPOSITORIES.get(
            directory, (directory, (), re.escape(directory) + "-"))
        listed.append((kind, Family(os.path.join(COMMONFABRIC, directory),
                                    (directory,) + others, mark, CODE)))
    for kind, directory in OTHER_REPOSITORIES.items():
        listed.append((kind, Family(os.path.join(DEV, directory), (kind,),
                                    kind, CODE)))
    for name, parent in SINGLE_COPIES.items():
        listed.append((name, Family(parent, (), "", re.escape(name))))
    found = dict(listed)
    if len(found) != len(listed):
        kinds = [kind for kind, _ in listed]
        raise ValueError("More than one repository gives its worktrees the "
                         "name %s." % ", ".join(sorted(
                             {kind for kind in kinds if kinds.count(kind) > 1})))
    return found


def repository(name):
    """The kind of the repository that goes by a name, or None."""
    return next((kind for kind, family in families().items()
                 if name.lower() in map(str.lower, family.names)), None)


def identifier_pattern(family):
    """The pattern for a worktree identifier, with the code as its group.

    Besides the family's own mark, any name the family goes by followed by
    a hyphen comes before the code, as in "labs-G7" or "cfs-3".
    """
    marks = [family.mark] + [re.escape(name) + "-" for name in family.names]
    return "(?:%s)(%s)" % ("|".join(marks), family.code)


# A title that opens with a list of worktrees, then a colon, then the rest of
# the title. Worktree identifiers are letters, digits, hyphens, and dots, where
# letters include non-ASCII ones such as "ω" and "ℂ", so a list never contains
# an emoji.
TITLE_HEAD = re.compile(r"([\w\s,#.-]*):\s*\S")

# The instruction file every denial refers to.
INSTRUCTIONS = os.path.join(CLAUDE_DIR, "starting-new-sessions.md")

# A session prompt carrying this line, with a reason, skips every check below.
_WAIVER_LEAD = r"^[ \t]*(?:[-*>][ \t]*)?Worktree checks waived"
WAIVER = re.compile(_WAIVER_LEAD + r":[ \t]*(\S.*?)\s*$", re.MULTILINE)
WAIVER_WITHOUT_REASON = re.compile(_WAIVER_LEAD + r"\b", re.MULTILINE)

# Punctuation a sentence may end with, which the forms below are written
# without and which is therefore removed before a first line is matched.
TRAILING_PUNCTUATION = re.compile(r"[.,;:!]+\s*$")

# The end of a sentence that another sentence follows.
SENTENCE_END = re.compile(r"[.!](?=\s)")

FIRST_LINE_FORMS = """The session prompt must open with a line or sentence that names the worktree
the new session is to work in, and nothing else, in one of these forms:

  Use REPO XX    a worktree, by its repository's name or short name and its
                 worktree code of one or two letters or digits, e.g.
                 "Use labs G7", "Use weaver U3", "Use cfs 3", "Use deno 2"
  Use XYZ        a worktree, by its worktree identifier, e.g. "Use G7",
                 "Use ωU3", "Use ℂ3", "Use INFRA2", "Use deno2",
                 "Use gvisor-T1", "Use labs-G7", "Use settings"
  Use REPO       a repository's main worktree, for a session that only reads
                 it, e.g. "Use specs"
  Use PATH       any other directory, as an absolute or ~-prefixed path,
                 which may contain spaces

Choose the worktree by following the session-spawning instructions, then issue
the start_session call again with that opening in place. Work that does not
belong in any of these can waive these checks; the instructions say how. To
change a proposal that cannot be started, dismiss it and propose it again."""


def opening(prompt):
    """(text, (kind, name, directory)) for the part of a session prompt
    that names a worktree, as in "Use labs G7." from "Use labs G7. Fix the
    gate." or from "Use labs G7.\\nFix the gate.".

    That part is the first non-blank line, cut short after one of its
    sentences. Since a path can contain what reads as the end of a
    sentence, as in "Use /Users/me/Mr. Smith", the longest cut that names
    an existing directory is taken, and otherwise the first sentence."""
    line = prompt.strip().partition("\n")[0]
    cuts = [line] + [line[:end.end()] for end in
                     reversed(list(SENTENCE_END.finditer(line)))]
    readings = [(cut.strip(), resolve(cut.strip())) for cut in cuts]
    return next((reading for reading in readings if reading[1][0]
                 and os.path.isdir(reading[1][2])), readings[-1])

REFERENCE = ("The session-spawning instructions are in %s. Read that file in "
             "full before trying again." % INSTRUCTIONS)


def deny(problem, guidance=FIRST_LINE_FORMS):
    reason = "\n\n".join(filter(None, (problem, guidance, REFERENCE)))
    json.dump({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }, sys.stdout)
    sys.exit(0)


def allow():
    sys.exit(0)


def waive(reason):
    json.dump({"systemMessage": "Session worktree checks waived: %s" % reason},
              sys.stdout)
    sys.exit(0)


def canonical(kind, name):
    """The one spelling of a worktree name that the gate compares."""
    name = name.lower()
    return name.upper() if families()[kind].names and name != MAIN else name


def worktree_path(kind, name):
    """The directory of a worktree, from its kind and name."""
    return os.path.join(families()[kind].parent, name)


def named(kind, name):
    """(kind, name, directory) for a worktree, from any spelling of its name."""
    name = canonical(kind, name)
    return kind, name, worktree_path(kind, name)


def from_path(spelled):
    """(kind, name, directory) for a directory named by its path.

    A path inside a worktree names that worktree, so that it gets the same
    checks as when it is named by its kind and name, including a path
    through a symbolic link to the worktree.
    """
    directory = os.path.realpath(os.path.expanduser(spelled))
    for kind, family in families().items():
        parent = os.path.realpath(family.parent)
        if contains(parent, directory) and directory != parent:
            entry = os.path.relpath(directory.lower(),
                                    parent.lower()).split(os.sep)[0]
            if (re.fullmatch(family.code, entry, re.IGNORECASE)
                    or family.names and entry == MAIN):
                return named(kind, entry)
    return "path", spelled, directory


def identifier(kind, name):
    """A worktree's identifier, as in "ωU3": the first alternative of its
    family's mark, followed by its code; or, for a main worktree, its
    repository's name."""
    if name == MAIN:
        return families()[kind].names[0]
    mark = families()[kind].mark.split("|")[0]
    return re.sub(r"\\(.)", r"\1", mark) + name


def label(kind, name):
    """A worktree as the session-spawning instructions write it, e.g.
    "labs G7"."""
    if name == MAIN:
        return "the main worktree of %s" % identifier(kind, name)
    if kind == "path" or not families()[kind].names:
        return name
    return "%s %s" % (kind, name)


def resolve_one(first_line):
    """Map one spelling of a first line to (kind, name, directory).

    No repository name or identifier starts with "/" or "~", so a line
    whose first word after "Use" does is a path, and the path runs to the
    end of the line, spaces included."""
    match = re.match(r"(?i:Use)\s+(?:(~?/\S.*?)|(\S+)(?:\s+(%s))?)\s*$"
                     % CODE, first_line)
    if match:
        path, spelled, code = match.groups()
        if path:
            return from_path(path)
        found = ((repository(spelled), code) if code
                 else title_worktree(spelled) or (None, None))
        if found[0]:
            return named(*found)
    return None, None, None


def resolve(first_line):
    """Map the first line of a session prompt to (kind, name, directory).

    The forms are written without a sentence's closing punctuation, so a
    line that does not resolve with such punctuation is resolved again
    without it. A path swallows the punctuation rather than failing to
    match, so a path that does not exist gives way to whatever the line
    names without the punctuation.
    """
    exact = resolve_one(first_line)
    trimmed_line = TRAILING_PUNCTUATION.sub("", first_line)
    if trimmed_line == first_line:
        return exact
    trimmed = resolve_one(trimmed_line)
    if exact[0] is None or (exact[0] == "path" and not os.path.isdir(exact[2])
                            and trimmed[0] is not None):
        return trimmed
    return exact


def near_miss(first_line):
    """A sentence naming what a first line that did not resolve got wrong."""
    names = [name for family in families().values() for name in family.names]
    match = re.match(r"Use\s+(%s)\s+(\S+?)[.,;:!]*(\s.*)?$"
                     % "|".join(map(re.escape, names)), first_line,
                     re.IGNORECASE)
    if match:
        spelled = match.group(1).lower()
        rest = (match.group(3) or "").strip()
        if rest:
            return ("\n\nThe line names %s %s and then carries further "
                    "text: \"%s\". The prompt opens by naming the worktree "
                    "and nothing else; everything else goes in a later "
                    "sentence or line."
                    % (spelled, match.group(2), rest))
        return ("\n\nThe line names a %s worktree as \"%s\". This form "
                "names a worktree by a code of one or two letters or digits, "
                "such as %s G7." % (spelled, match.group(2), spelled))
    if not re.match(r"Use\b", first_line, re.IGNORECASE):
        return ("\n\nThe line does not begin with the word \"Use\", which "
                "every form below begins with.")
    return ("\n\nThe line begins with \"Use\". What follows that word "
            "matches none of the forms below, or is followed by further text.")


def contains(directory, path):
    """Whether `path` is `directory` or something inside it.

    The comparison folds case because the volume these worktrees live on
    does, and follows symbolic links, so two spellings of one directory are
    one directory here.
    """
    directory = os.path.realpath(directory).lower()
    path = os.path.realpath(path or os.getcwd()).lower()
    return path == directory or path.startswith(directory + os.sep)


def title_worktree(item):
    """(kind, name) for a worktree identifier, such as an item of a title's
    list of worktrees, or None. An identifier that is a repository's name is
    that repository's main worktree, even when it also reads as another
    repository's name and a code."""
    item = item.strip()
    kind = repository(item)
    if kind:
        return kind, MAIN
    for kind, family in families().items():
        match = re.fullmatch(identifier_pattern(family), item, re.IGNORECASE)
        if match:
            return kind, canonical(kind, match.group(1))
    return None


def title_worktrees(title):
    """The (kind, name) of each worktree that a session title opens with.

    Titles take the form "WORKTREES: STATE SUMMARY", where WORKTREES is a
    comma-separated list and STATE an emoji. A title without that list
    starts with the emoji, and names no worktree even when its summary has
    a colon in it. Items in the list that name no worktree, such as a pull
    request number, are passed over. The state is not required, so a title
    that opens with a word and a colon, as in "CI: red main" or "Infra: red
    main", is read as naming the worktree that word identifies, if any.
    """
    match = TITLE_HEAD.match(title or "")
    if not match:
        return set()
    items = {title_worktree(item) for item in match.group(1).split(",")}
    return items - {None}



def live_claude_pids():
    result = subprocess.run(["ps", "-A", "-o", "pid=,comm="],
                            capture_output=True, text=True)
    pids = set()
    for line in result.stdout.splitlines():
        number, _, command = line.strip().partition(" ")
        if "claude" in command.lower() and number.isdigit():
            pids.add(int(number))
    return pids


def claude_sessions():
    """A Session for every running Claude Code session."""
    pids = live_claude_pids()
    sessions = []
    for path in glob.glob(os.path.join(CLAUDE_DIR, "sessions", "*.json")):
        try:
            with open(path, encoding="utf-8") as handle:
                record = json.load(handle)
        except (OSError, ValueError):
            continue
        if record.get("pid") in pids:
            sessions.append(Session(record.get("sessionId"), record.get("cwd"),
                                    record.get("name") or "", "Claude session",
                                    record.get("hostSessionId")))
    return sessions


def codex_sessions(state=CODEX_STATE):
    """A Session for every Codex thread that has a title, has not been
    archived, and is not a subagent's thread.

    A Codex thread lasts until it is archived, whether or not the Codex app
    is running, so it holds the worktrees its title names until then. A
    subagent's thread, such as one that Codex starts to review a command
    before it runs, works for the thread that started it, which is the one
    that holds the worktree.
    """
    paths = glob.glob(state)
    if not paths:
        return []
    newest = max(paths, key=lambda path: int(re.search(
        r"([0-9]+)\.sqlite$", path).group(1)))
    try:
        with closing(sqlite3.connect("file:%s?mode=ro" % newest,
                                     uri=True)) as database:
            rows = database.execute(
                "SELECT id, cwd, name FROM threads WHERE archived = 0 "
                "AND name != '' AND CASE WHEN json_valid(source) "
                "THEN json_extract(source, '$.subagent') END IS NULL")
            return [Session(*row, "Codex thread", None) for row in rows]
    except sqlite3.Error as error:
        deny("The Codex thread list in %s could not be read, so the gate "
             "cannot tell which worktrees Codex threads hold: %s"
             % (newest, error))


def code_harness(code):
    """The harness for which a worktree code is set aside, or None when the
    code is reserved and unused.

    Codes starting with 0 are reserved (0 collides with dogfood's port
    offset, and leading zeros collide in base 36). 1-9 are Codex's, A-V
    are Claude's, and W-Z are Antigravity's."""
    if not code:
        return None
    first = code[0].upper()
    if first == "0":
        return None
    if first.isdigit():
        return "codex"
    if "A" <= first <= "V":
        return "claude"
    if "W" <= first <= "Z":
        return "antigravity"
    return None


def antigravity_cwd(workspace_uris):
    """The first local directory path in an Antigravity workspace_uris JSON
    list, or ''."""
    if not workspace_uris:
        return ""
    try:
        uris = json.loads(workspace_uris)
    except ValueError:
        return ""
    if not isinstance(uris, list):
        return ""
    for uri in uris:
        if isinstance(uri, str) and uri.startswith("file://"):
            return urllib.parse.unquote(uri[len("file://"):])
    return ""


def antigravity_sessions(state=ANTIGRAVITY_STATE):
    """A Session for every top-level Antigravity conversation that has a title
    and has not been archived."""
    if not os.path.isfile(state):
        return []
    try:
        with closing(sqlite3.connect("file:%s?mode=ro" % state,
                                     uri=True)) as database:
            has_fts = bool(database.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'conversations_fts'"
            ).fetchone())
            if has_fts:
                rows = database.execute(
                    "SELECT s.conversation_id, s.workspace_uris, s.title "
                    "FROM conversation_summaries s "
                    "LEFT JOIN (SELECT conversation_id, MAX(archived) AS archived "
                    "FROM conversations_fts GROUP BY conversation_id) f "
                    "ON f.conversation_id = s.conversation_id "
                    "WHERE COALESCE(f.archived, 0) = 0 "
                    "AND s.title != '' AND s.nesting_depth = 0"
                )
            else:
                rows = database.execute(
                    "SELECT conversation_id, workspace_uris, title "
                    "FROM conversation_summaries "
                    "WHERE title != '' AND nesting_depth = 0"
                )
            return [Session(cid, antigravity_cwd(uris), title,
                            "Antigravity conversation", None)
                    for cid, uris, title in rows]
    except sqlite3.Error as error:
        deny("The Antigravity conversation list in %s could not be read, so "
             "the gate cannot tell which worktrees Antigravity conversations "
             "hold: %s" % (state, error))


@functools.cache
def live_sessions():
    """A Session for every session that can hold a worktree."""
    return claude_sessions() + codex_sessions() + antigravity_sessions()


def app_files(name, directory=APP_SESSIONS):
    """The paths of the desktop app's records whose file names match `name`.

    The app keeps one directory per account and organization, named
    <account>/<org> with a UUID for each. Directories beside those whose
    names go on past the UUID, such as "<org>.superseded.XXXXXX" or
    "<org>.before-recover.XXXXXXXX", hold copies set aside by account
    switching or session recovery, and are left out.
    """
    return [path for path in sorted(glob.glob(
                os.path.join(directory, "*", "*", name)))
            if all(re.fullmatch(UUID, part)
                   for part in path.split(os.sep)[-3:-1])]


def read_record(path, marker=b""):
    """The app record in a file, or {} when it cannot be read or does not
    contain `marker`."""
    try:
        with open(path, "rb") as handle:
            data = handle.read()
        record = json.loads(data) if marker in data else {}
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def app_record(session, directory=APP_SESSIONS):
    """The desktop app's record of a session, or {} when it has none that
    can be read."""
    if not session.host:
        return {}
    records = map(read_record, app_files(session.host + ".json", directory))
    return next(filter(None, records), {})


def record_cards(record):
    """A Card for every card of the session in an app record that awaits the
    user's answer: every one that has not expired, unless the session has
    been archived."""
    if record.get("isArchived"):
        return []
    now = time.time() * 1000
    return [Card(card["id"], card["title"], card["prompt"],
                 record["sessionId"], record.get("title") or "")
            for card in record.get("backgroundTaskSuggestions") or []
            if (card.get("expiresAt") or math.inf) > now]


@functools.cache
def pending_cards(directory=APP_SESSIONS):
    """A Card for every card that awaits the user's answer.

    The records are large, so only those with the name of the field that
    lists cards are decoded."""
    return [card for path in app_files("local_*.json", directory)
            for card in record_cards(
                read_record(path, b'"backgroundTaskSuggestions"'))]


def awaiting_brief(sessions, caller, proposal, record=app_record):
    """The session the app opened when the user accepted the offer
    `proposal` that the session `caller` made, while that session still
    waits for its brief, or None.

    The app opens the session under the offer's title, and the session
    changes its title as soon as it starts work on its brief, so a session
    that still has the offer's title is waiting for its brief."""
    if not caller or not caller.host:
        return None
    for session in sessions:
        spawned = record(session).get("spawnedFrom")
        if (isinstance(spawned, dict) and spawned.get("taskId") == proposal
                and spawned.get("sessionId") == caller.host
                and spawned.get("title") and session.title == spawned["title"]):
            return session
    return None


def holds(session, kind, name, directory):
    """Whether a session is working in a worktree.

    Sessions mostly keep the directory they were started in and move
    between worktrees within it, so the worktrees a session's title names
    are what say where it works. The working directory counts as well.
    """
    return ((session.cwd and contains(directory, session.cwd))
            or (kind, name) in title_worktrees(session.title))


def occupant(kind, name, directory, others):
    """A description of a session working in a worktree, if there is one."""
    for session in others:
        if holds(session, kind, name, directory):
            return "the %s \"%s\"" % (session.description,
                                      session.title or session.id)
    return None


def worktree_is_dirty(directory):
    """Whether a git working tree has uncommitted changes. A directory of
    clones is not a working tree; the session given one checks the clones."""
    result = subprocess.run(["git", "-C", directory, "status", "--porcelain"],
                            capture_output=True, text=True)
    if result.returncode != 0:
        return False
    return bool(result.stdout.strip())


def check_worktree(payload, kind, name, directory, live, cards,
                   recipient=None):
    """Deny the call unless a worktree is outside the range reserved for
    Codex, is not this session's, is held by no other of the sessions that
    `live` lists than the one that is to receive the brief, is named by no
    card that `cards` lists and another session proposed, and is pristine.
    A main worktree, which sessions share, need only exist.

    This session's own cards are left out so that it can propose a session
    again, or replace a proposal with a better one before it dismisses the
    old one."""
    if name == MAIN:
        if not os.path.isdir(directory):
            deny("There is no directory %s." % directory)
        return
    here = label(kind, name)
    owner = code_harness(name)
    if owner is None:
        deny("%s starts with 0, which is reserved and unused because 0 "
             "collides with dogfood's port offset and leading zeros collide "
             "in base 36. Pick a worktree whose code starts with a letter "
             "from A to V." % here)
    if owner == "codex":
        deny("%s is reserved for Codex, which is given the worktrees whose "
             "codes start with 1 to 9. Pick a worktree whose code starts "
             "with a letter from A to V." % here)
    if owner == "antigravity":
        deny("%s is reserved for Antigravity, which is given the worktrees "
             "whose codes start with W to Z. Pick a worktree whose code "
             "starts with a letter from A to V." % here)

    own_id = payload.get("session_id")
    sessions = live()
    others = [s for s in sessions
              if (not own_id or s.id != own_id) and s != recipient]
    own = [s for s in sessions if own_id and s.id == own_id]
    own.append(Session(own_id, payload.get("cwd"), "", "Claude session", None))
    if any(holds(s, kind, name, directory) for s in own):
        deny("%s is the worktree this session is working in. A new session "
             "must be given a different worktree." % here)
    hosts = {s.host for s in own}
    others += [Session(None, None, card.title, "pending card of the session "
                       "\"%s\"," % (card.proposer or card.host), None)
               for card in cards() if card.host not in hosts]
    holder = occupant(kind, name, directory, others)
    if holder:
        deny("%s is in use by %s. Pick a worktree that no session is "
             "using and no pending card names." % (here, holder))
    if worktree_is_dirty(directory):
        deny("%s has uncommitted changes, so it is not pristine. Pick a "
             "different worktree, or land the work already in this one "
             "first. Do not discard it with git checkout, git restore, or "
             "git stash." % here)


def check_title(payload, title, live, cards):
    """Deny the call unless every worktree a title names passes the checks."""
    for kind, name in sorted(title_worktrees(title)):
        check_worktree(payload, kind, name, worktree_path(kind, name), live, cards)


def check(payload, live=live_sessions, record=app_record, cards=pending_cards):
    """Decide on the call a hook payload describes, given functions that
    list the live sessions, read the app's record of a session, and list the
    cards that await the user's answer."""
    tool_input = payload.get("tool_input") or {}
    prompt = tool_input.get("prompt") or ""
    title = tool_input.get("title") or ""
    proposal = tool_input.get("proposal_id")
    if not prompt.strip():
        if proposal:
            for card in cards():
                if card.id == proposal:
                    waiver = WAIVER.search(card.prompt)
                    if waiver:
                        waive(waiver.group(1))
                    check_title(payload, card.title, live, list)
            allow()
        if tool_input.get("initiation") == "offer":
            check_title(payload, title, live, cards)
            allow()

    waiver = WAIVER.search(prompt)
    if waiver:
        waive(waiver.group(1))
    if WAIVER_WITHOUT_REASON.search(prompt):
        deny("The session prompt waives the worktree checks but gives no "
             "reason. The waiver line takes the form \"Worktree checks "
             "waived: REASON\", and the reason is shown to the user when the "
             "session is spawned.")

    start, (kind, name, directory) = opening(prompt)
    if kind is None:
        if not start:
            deny("The session prompt does not open by naming a worktree: the "
                 "prompt is empty.")
        deny("The session prompt does not open by naming a worktree. It "
             "opens with:\n\n  %s%s" % (start, near_miss(start)))

    if kind == "path":
        if not os.path.isdir(directory):
            deny("There is no directory %s. A path runs to the end of the "
                 "line or of a sentence in it, so that line or sentence names "
                 "the directory and nothing else." % directory)
        check_title(payload, title, live, cards)
        allow()

    here = label(kind, name)
    if proposal and not title:
        caller = next((s for s in live() if s.id == payload.get("session_id")),
                      None)
        recipient = awaiting_brief(live(), caller, proposal, record)
        check_worktree(payload, kind, name, directory, live,
                       list if recipient else cards, recipient)
        offered = title_worktrees(recipient.title) if recipient else set()
        if (any(code != MAIN for _, code in offered)
                and (kind, name) not in offered):
            deny("The brief names %s, but the app opened the offer's session "
                 "under the title \"%s\", which does not name it. The brief "
                 "must name a worktree that the offer's title names."
                 % (here, recipient.title), None)
        allow()

    if (kind, name) not in title_worktrees(title):
        deny("The new session is to work in %s, so its title must be a "
             "session title that opens with \"%s: \", or with a "
             "comma-separated list of worktree identifiers that includes %s "
             "followed by \": \", and then a summary of what the new session "
             "will do, as in \"%s: ⚙️ Fix the gate\". Its title is:\n\n  %s"
             % (here, identifier(kind, name), identifier(kind, name),
                identifier(kind, name), title.strip() or "(empty)"), None)

    check_title(payload, title, live, cards)
    allow()


def main():
    """Check the call, denying it when the check itself fails, since a hook
    that fails lets the call through."""
    try:
        payload = json.load(sys.stdin)
    except ValueError as error:
        deny("The hook payload could not be parsed, so the session prompt "
             "could not be checked: %s" % error)
    try:
        check(payload)
    except Exception as error:
        deny("The gate failed while checking the session prompt: %r" % error)


if __name__ == "__main__":
    main()
