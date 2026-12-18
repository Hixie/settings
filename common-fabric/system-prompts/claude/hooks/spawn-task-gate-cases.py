#!/usr/bin/env python3
"""Cases for spawn-task-gate.py, the PreToolUse gate on spawning sessions.

Run it with no arguments. It drives the gate the way the harness does, by
handing it a hook payload on standard input and reading the decision it
writes on standard output, and it reports one line per case. The exit
status is 0 when every case decided the way it should and 1 otherwise.

The cases cover both directions: first lines the gate is to allow, and
first lines it is to deny. The allowed ones include spellings that differ
from the documented form only in punctuation or letter case, since a
prompt that names a worktree unambiguously is not turned away over
either. The denied ones check that a denial names what it objected to.

Live conditions decide what the cases can assume. The gate allows a
worktree only when no session works in it and it is pristine, so this file
finds such worktrees rather than naming them. The cases that need an
existing worktree use a labs worktree when one is free, and otherwise a
free existing worktree of another kind. The cases for a worktree held
through a session's title use the live sessions whose titles name one.
When live conditions rule a case out, the output says so on a "skip" line.
The case for a new session pointed at the spawning session's own worktree
passes that same worktree as the working directory, or the ID of the session
that holds it.

The cases also check how the gate reads the list of worktrees that opens a
session title, directly, for titles that name worktrees and titles that
only look as if they might.

No live session is ever waiting for the brief of an offer that this file
made, so the cases for briefs hand the gate made-up live sessions and app
records directly, in this process. The cases for pending cards do the same with
made-up cards. The cases for the dogfood and fishfood
instances and for main worktrees do the same, with a gate that reads a made-up
home directory.

A case that gives no title gets one that fits the worktree its prompt
names, so that it checks the prompt. The cases for the title give their
own. A case can also give further arguments of the call, such as an
initiation or a proposal ID.
"""

import contextlib
import glob
import importlib.util
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from unittest import mock

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "spawn-task-gate.py")
SESSION_ID = "spawn-task-gate-cases"


def load_gate(**environment):
    spec = importlib.util.spec_from_file_location("gate", HOOK)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(os.environ, environment):
        spec.loader.exec_module(module)
    return module


gate = load_gate()


def fitting_title(prompt):
    """A title that opens with the identifier of the worktree a prompt
    names, as the gate reads the prompt, or one with no identifier when it
    names none."""
    _, (kind, name, _) = gate.opening(prompt)
    if kind in (None, "path"):
        return "⚙️ Do the thing"
    return "%s: ⚙️ Do the thing" % gate.identifier(kind, name)


def decide(prompt, cwd, session_id=SESSION_ID, title=None, further=None):
    """The gate's output on one prompt, as parsed JSON, or None when it
    allowed the call, or a string when it failed."""
    if title is None:
        title = fitting_title(prompt)
    tool_input = {"prompt": prompt, "title": title}
    tool_input.update(further or {})
    payload = {"tool_input": {key: value for key, value in tool_input.items()
                              if value is not None},
               "cwd": cwd, "session_id": session_id}
    finished = subprocess.run([sys.executable, HOOK], input=json.dumps(payload),
                              capture_output=True, text=True)
    if finished.returncode != 0:
        return "ERROR: " + finished.stderr.strip()
    body = finished.stdout.strip()
    return json.loads(body) if body else None


def run(prompt, cwd, session_id=SESSION_ID, title=None, further=None):
    """The gate's decision on one prompt, as (decision, what it said)."""
    return interpret(decide(prompt, cwd, session_id, title, further))


def interpret(data):
    """A decision the gate wrote, as (decision, what it said)."""
    if isinstance(data, str):
        return "ERROR", data
    if data is None:
        return "ALLOW", ""
    hook = data.get("hookSpecificOutput")
    if hook and hook.get("permissionDecision") == "deny":
        reason = hook["permissionDecisionReason"]
        # A denial carries guidance and a reference to the session-spawning
        # instructions after the part saying what went wrong. The cases read
        # the latter.
        return "DENY", reason.split("\nThe session prompt must open")[0].strip()
    if "systemMessage" in data:
        return "WAIVE", data["systemMessage"]
    return "OTHER", json.dumps(data)


def refers_without_quoting(prompt):
    """Whether a denial of this prompt names the instruction file without
    quoting any line of it."""
    reason = decide(prompt, gate.COMMONFABRIC)["hookSpecificOutput"][
        "permissionDecisionReason"]
    with open(gate.INSTRUCTIONS, encoding="utf-8") as handle:
        lines = {line.strip() for line in handle if len(line.strip()) > 40}
    return (gate.INSTRUCTIONS in reason
            and not any(line in reason for line in lines))


def survey():
    """The live sessions, as the gate reads them."""
    return gate.live_sessions()


def held(sessions, kind, name):
    """Whether a live session works in a worktree, by its title or its
    working directory, or a pending card names it."""
    directory = gate.worktree_path(kind, name)
    return any((kind, name) in gate.title_worktrees(card.title)
               for card in gate.pending_cards()) or any(gate.holds(session, kind, name, directory)
               for session in sessions)


def free(sessions, kind, names, exists):
    """The first of `names` that no session holds, whose directory exists
    or does not as `exists` says, and which has no uncommitted changes.

    Which worktrees are free is a live condition, so the cases find one
    rather than naming one. This decides freedom without asking the gate,
    so that a case built on the answer checks the gate rather than
    repeating it.
    """
    for name in names:
        directory = gate.worktree_path(kind, name)
        if (os.path.isdir(directory) == exists and not held(sessions, kind, name)
                and not (exists and gate.worktree_is_dirty(directory))):
            return name
    return None


def held_by_title(sessions, kind):
    """(session ID, name) for a live session whose title names a worktree
    of this kind, in Claude's range, that no session was started in, or
    None."""
    for session in sessions:
        for found_kind, name in sorted(gate.title_worktrees(session.title)):
            directory = gate.worktree_path(kind, name)
            if (found_kind == kind and name != gate.MAIN
                    and gate.code_harness(name) == "claude"
                    and not any(other.cwd and gate.contains(directory, other.cwd)
                                for other in sessions)):
                return session.id, name
    return None


OFFER_TITLE = "ℂVQ: 🍄 Do the thing"
PARENT = gate.Session("parent", "/", "⚙️ Make offers", "Claude session",
                      "local_parent")
WAITING = gate.Session("child", "/", OFFER_TITLE, "Claude session",
                       "local_child")
RECORDS = {
    "local_child": {"spawnedFrom": {"taskId": "task_1", "title": OFFER_TITLE,
                                    "sessionId": "local_parent"}},
    "local_untitled": {"spawnedFrom": {"taskId": "task_1",
                                       "sessionId": "local_parent"}},
    "local_odd": {"spawnedFrom": ["task_1"]},
    "local_orphan": {"spawnedFrom": {"taskId": "task_1",
                                     "title": OFFER_TITLE}},
    "local_plain": {"spawnedFrom": {"taskId": "task_1", "title": "🍄 Do it",
                                    "sessionId": "local_parent"}},
    "local_word": {"spawnedFrom": {"taskId": "task_1", "title": "Infra: 🍄 Do it",
                                   "sessionId": "local_parent"}},
    "local_mixed": {"spawnedFrom": {"taskId": "task_1",
                                    "title": "labs, ℂVQ: 🍄 Do it",
                                    "sessionId": "local_parent"}},
}

# Sessions, the session that calls, and the proposal ID it gives, and
# whether the gate is to find the session waiting for that brief.
AWAITING = [
    ("waiting for its brief", [WAITING], PARENT, "task_1", True),
    ("already briefed", [WAITING._replace(title="ℂVQ: ⚙️ Do the thing")],
     PARENT, "task_1", False),
    ("another session's offer", [WAITING],
     PARENT._replace(host="local_other"), "task_1", False),
    ("another offer", [WAITING], PARENT, "task_2", False),
    ("caller unknown to the app", [WAITING._replace(host="local_orphan")],
     PARENT._replace(host=None), "task_1", False),
    ("caller not live", [WAITING], None, "task_1", False),
    ("offer without a title", [WAITING._replace(host="local_untitled",
                                                title="")],
     PARENT, "task_1", False),
    ("record of another shape", [WAITING._replace(host="local_odd")], PARENT,
     "task_1", False),
    ("session unknown to the app", [WAITING._replace(host=None)], PARENT,
     "task_1", False),
]


# Briefs for an offer, as the label, the live sessions, the prompt, the
# decision, and a phrase the decision must carry. Each brief is sent by
# PARENT for the offer "task_1".
BRIEFS = [
    ("for its offer's session", [PARENT, WAITING], "Use cfs VQ", "ALLOW", ""),
    ("naming another worktree", [PARENT, WAITING], "Use cfs VR", "DENY",
     "which does not name it"),
    ("after the session was briefed",
     [PARENT, WAITING._replace(title="ℂVQ: ⚙️ Do the thing")], "Use cfs VQ",
     "DENY", "in use by the Claude session"),
    ("for another session's offer",
     [PARENT._replace(host="local_other"), WAITING], "Use cfs VQ", "DENY",
     "in use by the Claude session"),
    ("for an offer naming no worktree",
     [PARENT, WAITING._replace(host="local_plain", title="🍄 Do it")],
     "Use cfs VQ", "ALLOW", ""),
    ("for an offer titled with a word",
     [PARENT, WAITING._replace(host="local_word", title="Infra: 🍄 Do it")],
     "Use infra VQ", "ALLOW", ""),
    ("naming a main worktree",
     [PARENT, WAITING._replace(host="local_mixed", title="labs, ℂVQ: 🍄 Do it")],
     "Use labs", "ALLOW", ""),
    ("naming another main worktree",
     [PARENT, WAITING._replace(host="local_mixed", title="labs, ℂVQ: 🍄 Do it")],
     "Use specs", "DENY", "which does not name it"),
]


def judge(judging, sessions, cwd, tool_input, cards=()):
    """The decision of the gate `judging` on a call that PARENT makes from
    `cwd`, made in this process with the given live sessions and pending cards
    and the records in RECORDS, as (decision, what it said)."""
    payload = {"tool_input": tool_input, "cwd": cwd, "session_id": PARENT.id}
    written = io.StringIO()
    with contextlib.redirect_stdout(written):
        try:
            judging.check(payload, lambda: sessions,
                          lambda session: RECORDS.get(session.host, {}),
                          lambda: cards)
        except SystemExit:
            pass
    body = written.getvalue().strip()
    return interpret(json.loads(body) if body else None)


def brief(sessions, prompt):
    """The gate's decision on a brief that PARENT sends for the offer
    "task_1"."""
    return judge(gate, sessions, "/", {"proposal_id": "task_1",
                                       "prompt": prompt + "\n\nDo it."})


def card(title, id="task_9", host="local_other", prompt="Use cfs VQ"):
    return gate.Card(id, title, prompt, host, "ℂVP: 🐤 Propose")


OTHERS = card(OFFER_TITLE)
OWN = card(OFFER_TITLE, host="local_parent")
WAIVED = OWN._replace(prompt="Task:\nDo it.\n\nWorktree checks waived: a reason.")
HOLDER = gate.Session("holder", "/", "ℂVQ: 🧱 Work", "Claude session",
                      "local_holder")
OTHER = gate.Session("other", "/", "ℂVP: 🐤 Propose", "Claude session",
                     "local_other")
NAMED = ("cfs VQ is in use by the pending card of the session \"ℂVP: 🐤 "
         "Propose\", \"%s\"" % OFFER_TITLE)

# Calls that PARENT makes while cards are pending, as the label, the cards,
# the live sessions, the arguments of the call, and the phrase a denial must
# carry ("" when the call is to be allowed).
PROPOSE = {"initiation": "own_initiative", "prompt": "Use cfs VQ\n\nDo it.",
           "title": OFFER_TITLE}
START = {"initiation": "user_asked", "proposal_id": "task_9"}
CARDS = [
    ("another session's", [OTHERS], [PARENT], PROPOSE, NAMED),
    ("another session's, in a list", [card("ωVQ, ℂVQ: 🐞 Do it")], [PARENT],
     PROPOSE, "cfs VQ is in use by the pending card"),
    ("another session's, caller not live", [OTHERS], [], PROPOSE, NAMED),
    ("another session's, after its own", [OWN, OTHERS], [PARENT], PROPOSE, NAMED),
    ("another live session's", [OTHERS], [PARENT, OTHER], PROPOSE, NAMED),
    ("another worktree", [card("ℂVR: 🐞 Do it")], [PARENT], PROPOSE, ""),
    ("no worktree", [card("🐞 Do it in ℂVQ")], [PARENT], PROPOSE, ""),
    ("none", [], [PARENT], PROPOSE, ""),
    ("its own", [OWN], [PARENT], PROPOSE, ""),
    ("its own, user asked", [OWN], [PARENT],
     {**PROPOSE, "initiation": "user_asked"}, ""),
    ("main worktree", [card("cfs: 💬 Read")], [PARENT],
     {"prompt": "Use labs\n\nRead.", "title": "labs: 💬 Read"}, ""),
    ("waived call", [OTHERS], [PARENT],
     {**PROPOSE, "prompt": "Do it.\n\nWorktree checks waived: a reason."}, ""),
    ("offer, another session's", [OTHERS], [PARENT],
     {"initiation": "offer", "title": OFFER_TITLE}, NAMED),
    ("offer, its own", [OWN], [PARENT],
     {"initiation": "offer", "title": OFFER_TITLE}, ""),
    ("brief, another session's", [OTHERS._replace(id="task_2")], [PARENT, WAITING],
     {"proposal_id": "task_1", "prompt": "Use cfs VQ\n\nDo it."}, ""),
    ("brief, no session waiting, another session's", [OTHERS], [PARENT],
     {"proposal_id": "task_1", "prompt": "Use cfs VQ\n\nDo it."}, NAMED),
    ("brief, its own offer's", [OWN._replace(id="task_1")], [PARENT, WAITING],
     {"proposal_id": "task_1", "prompt": "Use cfs VQ\n\nDo it."}, ""),
    ("start, held, as an offer", [OWN], [PARENT, HOLDER],
     {**START, "initiation": "offer"}, "cfs VQ is in use by"),
    ("start, free", [OWN], [PARENT], START, ""),
    ("start, caller not live", [OTHERS], [], START, ""),
    ("start, held", [OWN], [PARENT, HOLDER], START,
     "cfs VQ is in use by the Claude session \"ℂVQ: 🧱 Work\""),
    ("start, held, waived", [WAIVED], [PARENT, HOLDER], START, ""),
    ("start, named by another's card too",
     [OWN, OTHERS._replace(id="task_2")], [PARENT], START, ""),
    ("start, in its own worktree", [OWN],
     [PARENT._replace(title="ℂVQ: 🧱 Work")], START, "this session is working in"),
    ("title's other worktree held", [], [PARENT, HOLDER],
     {**PROPOSE, "prompt": "Use weaver VQ\n\nDo it.", "title": "ωVQ, ℂVQ: 🐞 Do it"},
     "cfs VQ is in use by"),
    ("title's other worktree named", [OTHERS], [PARENT],
     {**PROPOSE, "prompt": "Use weaver VQ\n\nDo it.", "title": "ωVQ, ℂVQ: 🐞 Do it"},
     NAMED),
    ("path, title's worktree held", [], [PARENT, HOLDER],
     {**PROPOSE, "prompt": "Use ~/dev\n\nDo it."}, "cfs VQ is in use by"),
    ("same code, another repository", [card("VQ: 🐞 Do it")], [PARENT], PROPOSE, ""),
    ("start, second worktree held",
     [card("ωVQ, ℂVQ: 🐞 Do it", host="local_parent")], [PARENT, HOLDER], START,
     "cfs VQ is in use by"),
    ("start, another card's worktree held",
     [OTHERS._replace(id="task_2"), card("ℂVR: 🐞 Do it", host="local_parent")],
     [PARENT, HOLDER], START, ""),
    ("start, names no worktree", [card("🐞 Do it", host="local_parent")],
     [PARENT, HOLDER], START, ""),
    ("start, card gone", [], [PARENT, HOLDER], START, ""),
]


def card_cases():
    """Each case for pending cards, as (label, whether the gate decided it
    the way it should, what it said)."""
    for label, cards, sessions, tool_input, phrase in CARDS:
        decision, detail = judge(gate, sessions, "/", tool_input, cards)
        expected = ("WAIVE" if "waived" in label else "DENY" if phrase
                    else "ALLOW")
        yield (label, decision == expected and phrase in detail,
               "%-6s %s" % (decision, detail))


def cards_read():
    """Whether the gate reads the pending cards from the app's records:
    those that have not expired, of sessions that have not been archived,
    and not from a copy of a record set aside beside it."""
    soon = time.time() * 1000 + 3600000
    open_card = {"id": "task_open", "title": "ℂZQ: 🐞 Do it", "prompt": "Use cfs ZQ",
                 "expiresAt": soon}
    org = "/".join(["a23bb978-92b8-47e3-9506-13ebf22aa322",
                    "1fa7757f-90cc-4983-affb-240281cd95d2"])
    records = [
        (org, "local_a", {"title": "A", "backgroundTaskSuggestions": [
            open_card, {"id": "task_old", "title": "ℂZR: 🐞 Old",
                        "prompt": "Use cfs ZR", "expiresAt": soon - 7200000},
            {"id": "task_undated", "title": "ℂZS: 🐞 No date",
             "prompt": "Use cfs ZS"}]}),
        (org, "local_b", {"isArchived": True, "backgroundTaskSuggestions": [
            {**open_card, "id": "task_archived"}]}),
        (org, "local_c", {"title": "C"}),
        (org + ".superseded.Ab12Cd", "local_a", {
            "backgroundTaskSuggestions": [{**open_card, "id": "task_copy"}]}),
    ]
    with tempfile.TemporaryDirectory() as directory:
        for folder, host, record in records:
            path = os.path.join(directory, folder, host + ".json")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"sessionId": host, **record}, handle)
        with open(os.path.join(directory, org, "local_bad.json"), "w",
                  encoding="utf-8") as handle:
            handle.write('{"backgroundTaskSuggestions": [')
        found = gate.pending_cards(directory)
    return found == [
        gate.Card("task_open", "ℂZQ: 🐞 Do it", "Use cfs ZQ", "local_a", "A"),
        gate.Card("task_undated", "ℂZS: 🐞 No date", "Use cfs ZS", "local_a", "A")]


def card_file_denies():
    """Whether the hook, run in a made-up home directory as the harness runs
    it, denies a call for a worktree that a card on disk names, and allows
    one for another worktree."""
    with tempfile.TemporaryDirectory() as home:
        os.makedirs(os.path.join(home, "dev", "commonfabric", "cfs", "root"))
        path = os.path.join(home, "Library", "Application Support", "Claude",
                            "claude-code-sessions",
                            "a23bb978-92b8-47e3-9506-13ebf22aa322",
                            "1fa7757f-90cc-4983-affb-240281cd95d2", "local_a.json")
        os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"sessionId": "local_a", "backgroundTaskSuggestions": [
                {"id": "task_1", "title": OFFER_TITLE, "prompt": "Use cfs VQ"}]},
                handle)
        with mock.patch.dict(os.environ, HOME=home):
            return [run("Use cfs %s" % name, home, title="ℂ%s: ⚙️ Do it" % name)[0]
                    for name in ("VQ", "VR")] == ["DENY", "ALLOW"]


def worker(title, cwd="/"):
    return gate.Session("holder", cwd, title, "Claude session", None)


def judged(judging, title, rows):
    """Each case of `rows`, as (label, whether the gate `judging` decided it
    the way it should, what it said). A row is the label, the live sessions,
    the prompt, the phrase a denial must carry ("" when the call is to be
    allowed), and optionally the title, in place of the one given, and the
    working directory. A row with an empty prompt is an offer."""
    for label, sessions, prompt, phrase, *extra in rows:
        given, cwd = extra + [title, judging.COMMONFABRIC][len(extra):]
        decision, detail = judge(judging, sessions, cwd, {
            "prompt": prompt, "title": given, "initiation": "offer"})
        yield (label, phrase in detail
               and decision == ("DENY" if phrase else "ALLOW"),
               "%-6s %s" % (decision, detail))


def instance_cases():
    """Each case for the dogfood and fishfood instances, as (label, whether
    the gate decided it the way it should, what it said), in a made-up home
    directory. There, dogfood holds a clone with uncommitted changes, the
    contraptions repository has uncommitted changes, and the settings
    repository is clean."""
    with tempfile.TemporaryDirectory() as home:
        dev = os.path.join(home, "dev")
        commonfabric = os.path.join(dev, "commonfabric")
        fishfood = os.path.join(commonfabric, "fishfood")
        os.makedirs(os.path.join(commonfabric, "weaver", "root"))
        for tree in ("commonfabric/fishfood/cfs", "commonfabric/fishfood/weaver",
                     "commonfabric/dogfood/cfs", "commonfabric/dogfood/weaver",
                     "settings", "contraptions"):
            subprocess.run(["git", "init", "-q", os.path.join(dev, tree)],
                           check=True)
        for tree in ("commonfabric/dogfood/weaver", "contraptions"):
            with open(os.path.join(dev, tree, "scratch.txt"), "w",
                      encoding="utf-8"):
                pass
        judging = load_gate(HOME=home)

        used = "in use by the Claude session"
        title = "dogfood, fishfood, settings: ⚙️ Do it"
        yield from judged(judging, title, [
            ("free", [], "Use fishfood", ""),
            ("free, by path inside", [], "Use %s/cfs" % fishfood, ""),
            ("free, not in title", [], "Use %s/cfs" % fishfood,
             "opens with \"fishfood: \"", "⚙️ Do it"),
            ("held by a title", [worker("ωU3, Fishfood: 🐤 Update")],
             "Use fishfood", used),
            ("held by a title, by path inside", [worker("fishfood: 🐤 Update")],
             "Use %s/weaver/apple" % fishfood, used),
            ("held by a session in it", [worker("🐤 Update", fishfood)],
             "Use fishfood", used),
            ("held by a session in a clone",
             [worker("🐤 Update", os.path.join(fishfood, "weaver", "apple"))],
             "Use fishfood", used),
            ("other instance held", [worker("dogfood: 🐤 Update")],
             "Use fishfood", "", "fishfood: ⚙️ Do it"),
            ("session beside it", [worker("🐤 Update", commonfabric),
                                   worker("🐤 Update", fishfood + "s")],
             "Use fishfood", ""),
            ("worktree of a repository in it held", [worker("ωZQ: 🐤 Update")],
             "Use fishfood", ""),
            ("uncommitted changes in a clone", [], "Use dogfood", ""),
            ("repository, free", [], "Use settings", ""),
            ("uncommitted changes in a repository", [], "Use contraptions",
             "uncommitted changes", "contraptions: ⚙️ Do it"),
            ("with a code", [], "Use fishfood-E0",
             "does not open by naming a worktree"),
            ("misspelled", [], "Use fishfoods",
             "does not open by naming a worktree"),
            ("own", [], "Use fishfood", "this session is working in", title,
             os.path.join(fishfood, "cfs")),
            ("offer, free", [], "", "", "fishfood: ⚙️ Do it"),
            ("offer, held", [worker("fishfood: 🐤 Update")], "", used),
        ])
        for path in ("contraptions", "settings", "usable-git",
                     "commonfabric/dogfood", "commonfabric/fishfood"):
            found = judging.from_path(os.path.join(dev, path, "src"))[:2]
            name = os.path.basename(path)
            yield "path inside %s" % name, found == (name, name), found[0]


def main_worktree_cases():
    """Each case for main worktrees, as (label, whether the gate decided it
    the way it should, what it said), in a made-up home directory. There,
    the main worktree of specs has uncommitted changes, land is a directory
    with no main worktree, fab, fab-ui and Upper are repositories, and cliffy
    has no main worktree."""
    with tempfile.TemporaryDirectory() as home:
        dev = os.path.join(home, "dev")
        commonfabric = os.path.join(dev, "commonfabric")
        for path in ("commonfabric/labs/G7", "commonfabric/land",
                     "denoland/root", "settings"):
            os.makedirs(os.path.join(dev, path))
        for repository in ("labs", "cfs", "weaver", "infra", "web-weaver",
                           "specs", "fab", "fab-ui", "Upper", "fbrc.social"):
            os.makedirs(os.path.join(commonfabric, repository, "root", "docs"))
        specs = os.path.join(commonfabric, "specs", "root")
        os.makedirs(os.path.join(specs, "docs", "two words"))
        spaced = os.path.join(home, "Library", "Application Support", "scratch")
        dotted = os.path.join(home, "Mr. Smith! Hi. there")
        os.makedirs(spaced)
        os.makedirs(dotted)
        subprocess.run(["git", "init", "-q", specs], check=True)
        with open(os.path.join(specs, "scratch.txt"), "w", encoding="utf-8"):
            pass
        judging = load_gate(HOME=home)

        for title, expected in [
            ("labs, specs, G7: 💬 Compare",
             {("labs", "root"), ("specs", "root"), ("labs", "G7")}),
            ("cfs, weaver, infra, deno, cliffy, fbrc.social: 💬 Read",
             {(kind, "root") for kind in ("cfs", "weaver", "infra", "deno",
                                          "cliffy", "fbrc.social")}),
            ("web: 💬 Other name", {("web", "root")}),
            ("web-weaver, commonfabric-weaver: 💬 Other names",
             {("web", "root"), ("weaver", "root")}),
            ("Infra, upper: 💬 Other case",
             {("infra", "root"), ("Upper", "root")}),
            ("web-E0, fab-E0, fab-ui-E0: 🧱 Codes",
             {("web", "E0"), ("fab", "E0"), ("fab-ui", "E0")}),
            ("fab-ui: 💬 Repository whose name reads as a worktree",
             {("fab-ui", "root")}),
            ("settings: 🧱 Single copy", {("settings", "settings")}),
            ("Land: the plane", set()),
            ("root, ω, ℂ, denoland, labs-root, labs root: 💬 No identifiers",
             set()),
            ("💬 Read labs, specs: which is better", set()),
        ]:
            found = judging.title_worktrees(title)
            yield "title %r" % title, found == expected, sorted(found)
        for kind, name in (("labs", "labs"), ("web", "web-weaver"),
                           ("deno", "deno"), ("fbrc.social", "fbrc.social"),
                           ("Upper", "Upper")):
            found = judging.identifier(kind, "root")
            yield ("identifier of %s" % name, found == name
                   and judging.title_worktree(name) == (kind, "root"), found)
        for path, expected in [
            ("commonfabric/labs/root", ("labs", "root")),
            ("commonfabric/LABS/Root/docs", ("labs", "root")),
            ("commonfabric/web-weaver/root", ("web", "root")),
            ("denoland/root/cli", ("deno", "root")),
            ("commonfabric/labs/G7/root", ("labs", "G7")),
            ("commonfabric/labs/roots", ("path",)),
            ("commonfabric/labs", ("path",)),
            ("commonfabric/land/root", ("path",)),
            ("root", ("path",)),
        ]:
            found = judging.from_path(os.path.join(dev, path))[:2]
            yield "path %s" % path, found[:len(expected)] == expected, found

        reader = worker("labs, specs: 💬 Read")
        yield from judged(judging, "labs, specs, G7: ⚙️ Do it", [
            ("free", [], "Use labs", ""),
            ("read by a title", [reader, reader], "Use labs.", ""),
            ("read by a session in it", [worker("💬 Read", specs)],
             "Use specs", ""),
            ("path inside, read", [reader], "Use %s/docs" % specs, ""),
            ("sentence after", [reader], "Use specs. Read the rules.", ""),
            ("read by the calling session",
             [PARENT._replace(title="labs: 💬 Read")], "Use labs", "", "labs: 💬 Do it",
             os.path.join(commonfabric, "labs", "root")),
            ("uncommitted changes", [], "Use specs", ""),
            ("not in title", [], "Use specs", "opens with \"specs: \"",
             "labs: ⚙️ Do it"),
            ("path, not in title", [], "Use %s" % specs,
             "main worktree of specs", "⚙️ Do it"),
            ("a worktree's title", [], "Use labs", "opens with \"labs: \"",
             "G7: ⚙️ Do it"),
            ("worktree, main worktree's title", [], "Use labs G7",
             "opens with \"G7: \"", "labs: ⚙️ Do it"),
            ("further text", [], "Use labs for the gates",
             "does not open by naming a worktree"),
            ("no main worktree", [], "Use land",
             "does not open by naming a worktree"),
            ("missing", [], "Use cliffy", "There is no directory",
             "cliffy: ⚙️ Do it"),
            ("path, then a code", [], "Use %s G7" % specs,
             "There is no directory %s G7" % os.path.realpath(specs)),
            ("path with spaces", [], "Use %s" % spaced, ""),
            ("path with spaces, then a sentence", [],
             "Use %s. Do it." % spaced, ""),
            ("path with spaces, missing", [], "Use %s/no such folder" % spaced,
             "There is no directory"),
            ("path with spaces, then text", [], "Use %s and do it" % spaced,
             "There is no directory"),
            ("path with sentence ends", [], "Use %s" % dotted, ""),
            ("path with sentence ends, then a sentence", [],
             "Use %s. Do it. Then stop." % dotted, ""),
            ("path, then a sentence after \"!\"", [], "Use %s! Hi" % spaced,
             ""),
            ("path with sentence ends, cut short, missing", [],
             "Use %s/Mr. Smith" % spaced,
             "There is no directory %s/Mr." % os.path.realpath(spaced)),
            ("path with spaces inside a worktree, not in title", [],
             "Use %s/docs/two words" % specs, "main worktree of specs",
             "⚙️ Do it"),
            ("repository and code that read as a repository, held",
             [worker("fab: 💬 Read", os.path.join(commonfabric, "fab", "UI"))],
             "Use fab UI", "is to work in fab UI"),
            ("as a code", [], "Use labs root",
             "names a labs worktree as \"root\""),
            ("worktree beside it held", [worker("G7: 🧱 Work")], "Use labs",
             "", "labs: ⚙️ Do it"),
            ("worktree held, main worktree read",
             [reader, worker("G7: 🧱 Work")], "Use labs G7",
             "in use by the Claude session \"G7: 🧱 Work\""),
            ("worktree, main worktree read", [reader], "Use labs G7", ""),
            ("single copy, held", [worker("settings: 🧱 Work")],
             "Use settings", "in use by", "settings: ⚙️ Do it"),
            ("offer, read", [reader], "", "", "labs: ⚙️ Do it"),
            ("offer, read and held", [reader, worker("G7: 🧱 Work")], "",
             "in use by", "labs, G7: ⚙️ Do it"),
        ])


def codex_threads_read():
    """Whether the gate reads, from the newest Codex state database, the
    threads that have a title, have not been archived, and are not a
    subagent's, and no others."""
    threads = [
        ("kept", "exec", "ℂZQ: 🧱 Work", 0),
        ("from the app", "vscode", "ωZQ: 🧱 Work", 0),
        ("subagent", '{"subagent":{"other":"guardian"}}', "Guardian review", 0),
        ("archived", "exec", "ℂZR: 🧱 Work", 1),
        ("untitled", "exec", "", 0),
    ]
    with tempfile.TemporaryDirectory() as directory:
        for number, rows in ((4, [("old", "exec", "Old", 0)]), (10, threads)):
            with contextlib.closing(sqlite3.connect(os.path.join(
                    directory, "state_%d.sqlite" % number))) as database:
                database.execute("CREATE TABLE threads (id TEXT, cwd TEXT, "
                                 "name TEXT, archived INTEGER, source TEXT)")
                database.executemany(
                    "INSERT INTO threads VALUES (?, '/', ?, ?, ?)",
                    [(id, name, archived, source)
                     for id, source, name, archived in rows])
                database.commit()
        found = gate.codex_sessions(os.path.join(directory, "state_*.sqlite"))
    return sorted(session.id for session in found) == ["from the app", "kept"]


def paths_through_linked_home():
    """Whether, with a home directory reached through a symbolic link, the
    gate reads a path to a worktree, spelled through the link or not, as
    that worktree, and a path outside every worktree as a path."""
    with tempfile.TemporaryDirectory() as directory:
        real = os.path.join(directory, "real")
        commonfabric = os.path.join(real, "dev", "commonfabric")
        os.makedirs(os.path.join(commonfabric, "cfs", "root"))
        os.makedirs(os.path.join(commonfabric, "cfs", "Z9"))
        os.symlink("cfs", os.path.join(commonfabric, "loom"))
        home = os.path.join(directory, "home")
        os.symlink(real, home)
        spelled = [os.path.join(home, "dev", "commonfabric", "cfs", "Z9"),
                   os.path.join(home, "dev", "commonfabric", "loom", "Z9"),
                   os.path.join(commonfabric, "cfs", "Z9"),
                   os.path.join(home, "dev")]
        found = list(map(load_gate(HOME=home).from_path, spelled))
    return [each[:2] for each in found] == [
        ("cfs", "Z9"), ("cfs", "Z9"), ("cfs", "Z9"), ("path", spelled[3])]


def app_records_read():
    """Whether the gate reads an app record that is well formed, and reads
    a missing, malformed or non-object record, or a copy set aside beside
    the app's records, as no record."""
    with tempfile.TemporaryDirectory() as directory:
        org = os.path.join(directory, "a23bb978-92b8-47e3-9506-13ebf22aa322",
                           "1fa7757f-90cc-4983-affb-240281cd95d2")
        os.makedirs(org)
        os.makedirs(org + ".superseded.Ab12Cd")
        with open(os.path.join(org + ".superseded.Ab12Cd", "local_copy.json"),
                  "w", encoding="utf-8") as handle:
            handle.write('{"spawnedFrom": {}}')
        for host, text in (("local_good", '{"spawnedFrom": {}}'),
                           ("local_bad", '{"spawnedFrom": '),
                           ("local_list", "[1]")):
            with open(os.path.join(org, host + ".json"), "w",
                      encoding="utf-8") as handle:
                handle.write(text)
        read = {host: gate.app_record(WAITING._replace(host=host), directory)
                for host in ("local_good", "local_bad", "local_list",
                             "local_copy", "local_missing", None)}
    return read == {"local_good": {"spawnedFrom": {}}, "local_bad": {},
                    "local_list": {}, "local_copy": {}, "local_missing": {},
                    None: {}}


def antigravity_conversations_read():
    """Whether the gate reads, from conversation_summaries.db, the top-level
    conversations that have a title and have not been archived, and no
    others."""
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "conversation_summaries.db")
        with contextlib.closing(sqlite3.connect(path)) as db:
            db.execute(
                "CREATE TABLE conversation_summaries "
                "(conversation_id TEXT, title TEXT, workspace_uris TEXT, nesting_depth INTEGER)"
            )
            db.execute(
                "CREATE TABLE conversations_fts "
                "(conversation_id TEXT, archived INTEGER)"
            )
            db.executemany(
                "INSERT INTO conversation_summaries VALUES (?, ?, ?, ?)",
                [
                    ("kept", "W1: 🧱 Work", '["file:///tmp/work"]', 0),
                    ("subagent", "W2: 🧱 Sub", '["file:///tmp/work"]', 1),
                    ("archived", "W3: 🧱 Old", '["file:///tmp/work"]', 0),
                    ("untitled", "", '["file:///tmp/work"]', 0),
                ],
            )
            db.executemany(
                "INSERT INTO conversations_fts VALUES (?, ?)",
                [("kept", 0), ("archived", 1)],
            )
            db.commit()
        found = gate.antigravity_sessions(path)
    return [(s.id, s.cwd, s.title) for s in found] == [
        ("kept", "/tmp/work", "W1: 🧱 Work")
    ]


def names_in(kind):
    """The codes of the existing worktrees of a kind in Claude's range."""
    family = gate.families()[kind]
    for directory in sorted(glob.glob(os.path.join(family.parent, "*"))):
        name = os.path.basename(directory)
        if (os.path.isdir(directory)
                and re.fullmatch(family.code, name, re.IGNORECASE)
                and gate.code_harness(name) == "claude"):
            yield gate.canonical(kind, name)


def free_existing(sessions):
    """(kind, name) for a free worktree that exists, preferring labs, or
    None."""
    kinds = sorted((kind for kind, family in gate.families().items()
                    if family.code == gate.CODE),
                   key=lambda kind: kind != "labs")
    for kind in kinds:
        name = free(sessions, kind, names_in(kind), True)
        if name:
            return kind, name
    return None


# Titles, and the (kind, name) of each worktree the gate is to read from them.
TITLES = [
    ("B0: 🐤 Judge three publisher follow-ups", {("labs", "B0")}),
    ("ωU3, ℂ3, INFRA2, deno1: 🧱 Work across seams",
     {("weaver", "U3"), ("cfs", "3"), ("infra", "2"), ("deno", "1")}),
    ("ℂC0, gvisor-T1, web-A1, cliffy2, settings: 🧱 Other repositories",
     {("cfs", "C0"), ("gvisor", "T1"), ("web", "A1"), ("cliffy", "2"),
      ("settings", "settings")}),
    ("dynabook-E0, INFRAE1, fbrc.social-E0: 🧱 Repository with a dot",
     {("dynabook", "E0"), ("infra", "E1"), ("fbrc.social", "E0")}),
    ("FBRC.social-e0: 🧱 Repository with a dot, other case",
     {("fbrc.social", "E0")}),
    ("D4, fbrc-social-E0, fbrcxsocial-E1: 🧱 No dot", {("labs", "D4")}),
    ("𝛌E1, λE2, loom-E3, cfs-E4: 🧱 Only the current name of cfs",
     {("cfs", "E4")}),
    ("ℭE1, μE2: 🧱 Marks of no repository", set()),
    ("web-weaver-A1: 🧱 Full repository name", {("web", "A1")}),
    ("b0, ωu3: 🧱 Lowercase names", {("labs", "B0"), ("weaver", "U3")}),
    ("D4, #35657: 🐤 Pull request in the list", {("labs", "D4")}),
    ("dogfood, Fishfood: 🧱 Both instances",
     {("dogfood", "dogfood"), ("fishfood", "fishfood")}),
    ("dogfoods, fishfood-E0, dog-food: 🧱 No instance", set()),
    ("🧱 Update fishfood: dogfood comes later", set()),
    ("CI: red main on B3", {("labs", "CI")}),
    ("Fix: bug", set()),
    ("🧱 Compare A, B0: which is better", set()),
    ("🧱 Fix: 🐛 the thing", set()),
    ("🧱 Compare v1.2, fbrc.social-E0: which is better", set()),
    ("Fix v1.2: bug", set()),
    ("Move fbrc.social-E0: bug", set()),
    ("⏳ Waiting on the Workspace domain change", set()),
    ("", set()),
]


def cases(sessions):
    """Every case, as (label, prompt, working directory, decision), and
    optionally the session ID to use, a phrase the decision must carry, the
    title, and further arguments of the call, followed by a sentence for
    each case that live conditions ruled out."""
    here = gate.COMMONFABRIC
    skipped = []
    existing = free_existing(sessions)
    weaver = free(sessions, "weaver", [letter + digit for letter in "VUTSR"
                                       for digit in "9876543210"], False)
    cfs = free(sessions, "cfs", [letter + digit for letter in "VUTSR"
                                 for digit in "9876543210"], False)
    infra = free(sessions, "infra", [letter + digit for letter in "VUTSR"
                                     for digit in "9876543210"], False)
    labs = free(sessions, "labs", [letter + digit for letter in "VUTSR"
                                   for digit in "9876543210"], False)
    for kind, found in (("existing", existing), ("weaver", weaver),
                        ("cfs", cfs), ("infra", infra),
                        ("nonexistent labs", labs)):
        if found is None:
            raise SystemExit("No free %s worktree could be found for the "
                             "cases that need one. Free one and run this "
                             "again." % kind)
    kind, name = existing
    if kind != "labs":
        skipped.append("No labs worktree is free, so the cases that need an "
                       "existing worktree use %s instead."
                       % gate.label(kind, name))
    use = "Use %s" % gate.label(kind, name)
    path = gate.worktree_path(kind, name)
    listed = [
        ("plain", "%s\n\nDo the thing." % use, here, "ALLOW"),
        ("period", "%s.\n\nDo the thing." % use, here, "ALLOW"),
        ("comma", "%s,\n\nDo the thing." % use, here, "ALLOW"),
        ("colon", "%s:\n\nDo the thing." % use, here, "ALLOW"),
        ("sentence after", "%s. Do the thing." % use, here, "ALLOW"),
        ("sentences after", "  %s! Do it. Then stop.\n\nMore." % use, here,
         "ALLOW"),
        ("identifier, sentence after", "Use %s. Do it."
         % gate.identifier(kind, name), here, "ALLOW"),
        ("path, sentence after", "Use ~/dev. Do the thing.", here, "ALLOW"),
        ("period without space", "%s.Do the thing." % use, here, "DENY",
         SESSION_ID, "It opens with:\n\n  %s.Do the thing." % use),
        ("prose, then sentence", "%s for the gates. Do it." % use, here,
         "DENY", SESSION_ID, "further text"),
        ("Use, no form, sentence after", "Use frobnicate. Do the thing.",
         here, "DENY", SESSION_ID, "It opens with:\n\n  Use frobnicate."),
        ("lowercase use", "u%s\n\nDo it." % use[1:], here, "ALLOW"),
        ("lowercase name", "%s.\n\nDo it." % use.lower(), here, "ALLOW"),
        ("leading blank lines", "\n\n%s.\n\nDo it." % use, here, "ALLOW"),
        ("identifier", "Use %s.\n\nDo it." % gate.identifier(kind, name), here,
         "ALLOW"),
        ("name and hyphen", "Use %s-%s\n\nDo it." % (kind, name), here,
         "ALLOW"),
        ("full name and hyphen", "Use commonfabric-weaver-%s\n\nDo it."
         % weaver, here, "ALLOW"),
        ("cfs name and hyphen", "Use cfs-%s\n\nDo it." % cfs, here,
         "ALLOW"),
        ("cfs former name and hyphen", "Use loom-%s\n\nDo it." % cfs, here,
         "DENY", SESSION_ID, "does not open by naming a worktree"),
        ("labs name and hyphen", "Use labs-%s\n\nDo it." % labs, here,
         "ALLOW"),
        ("identifier without Use", "ω%s\n\nDo it." % weaver, here, "DENY",
         SESSION_ID, "does not begin with the word"),
        ("weaver", "Use weaver %s\n\nDo the thing." % weaver, here, "ALLOW"),
        ("weaver, lowercase name",
         "Use weaver %s.\n\nDo it." % weaver.lower(), here, "ALLOW"),
        ("weaver, full name", "Use commonfabric-weaver %s\n\nDo it." % weaver,
         here, "ALLOW"),
        ("weaver identifier", "Use ω%s\n\nDo it." % weaver, here, "ALLOW"),
        ("infra identifier, period", "Use INFRA%s.\n\nDo it." % infra, here,
         "ALLOW"),
        ("infra", "Use infra %s\n\nDo it." % infra, here, "ALLOW"),
        ("cfs, period", "Use cfs %s.\n\nDo the thing." % cfs, here, "ALLOW"),
        ("cfs former name", "Use loom %s\n\nDo the thing." % cfs, here,
         "DENY", SESSION_ID, "does not open by naming a worktree"),
        ("cfs identifier", "Use ℂ%s\n\nDo the thing." % cfs, here, "ALLOW"),
        ("cfs former identifier", "Use 𝛌%s\n\nDo the thing." % cfs, here,
         "DENY", SESSION_ID, "does not open by naming a worktree"),
        ("cfs former Greek identifier", "Use λ%s\n\nDo it." % cfs, here,
         "DENY", SESSION_ID, "does not open by naming a worktree"),
        ("mark of no repository", "Use ℭ%s\n\nDo the thing." % cfs, here,
         "DENY", SESSION_ID, "does not open by naming a worktree"),
        ("path", "Use ~/dev\n\nDo the thing.", here, "ALLOW"),
        ("path, period", "Use ~/dev.\n\nDo the thing.", here,
         "ALLOW"),
        ("path to worktree, period", "Use %s.\n\nDo it." % path, here,
         "ALLOW"),
        ("path inside worktree", "Use %s/%s\n\nDo it."
         % (path, os.listdir(path)[0]), here, "ALLOW"),
        ("path, lowercase use", "use %s\n\nDo it." % path, here, "ALLOW"),
        ("waiver", "Do the thing.\n\nWorktree checks waived: a Codex repo.",
         here, "WAIVE"),

        ("no Use line", "Deflake the gates.\n", here, "DENY"),
        ("empty prompt", "", here, "DENY"),
        ("Use, no form", "Use frobnicate\n\nDo the thing.", here, "DENY"),
        ("labs name too long", "Use labs FOO\n\nDo the thing.", here, "DENY",
         SESSION_ID, "one or two letters or digits"),
        ("worktree plus prose", "%s for the gates\n\nDo it." % use,
         here, "DENY", SESSION_ID, "further text"),
        ("nonexistent labs", "Use labs %s\n\nDo the thing." % labs, here,
         "ALLOW"),
        ("nonexistent labs by id", "Use %s\n\nDo the thing." % labs, here,
         "ALLOW"),
        ("nonexistent gvisor", "Use gvisor-VQ\n\nDo the thing.", here,
         "ALLOW"),
        ("nonexistent web", "Use web-VQ\n\nDo the thing.", here, "ALLOW"),
        ("dotted name", "Use fbrc.social VQ\n\nDo it.", here, "ALLOW"),
        ("dotted name, period", "Use fbrc.social VQ.\n\nDo it.", here,
         "ALLOW"),
        ("dotted identifier", "Use fbrc.social-VQ\n\nDo it.", here, "ALLOW"),
        ("dotted identifier, sentence", "Use fbrc.social-VQ. Do it.", here,
         "ALLOW"),
        ("dotted identifier, no dot", "Use fbrc-social-VQ\n\nDo it.", here,
         "DENY", SESSION_ID, "does not open by naming a worktree"),
        ("dotted identifier, other mark", "Use fbrcxsocial-VQ\n\nDo it.",
         here, "DENY", SESSION_ID, "does not open by naming a worktree"),
        ("dotted name too long", "Use fbrc.social FOO\n\nDo it.", here,
         "DENY", SESSION_ID, "names a fbrc.social worktree as \"FOO\""),
        ("own dotted worktree", "Use fbrc.social-VQ\n\nDo it.",
         os.path.join(here, "fbrc.social", "VQ"), "DENY", SESSION_ID,
         "this session is working in"),
        ("title, dotted list", "Use fbrc.social-VQ\n\nDo it.", here,
         "ALLOW", SESSION_ID, "", "ω%s, fbrc.social-VQ: ⚙️ Do it" % weaver),
        ("title, other dotted worktree", "Use fbrc.social-VQ\n\nDo it.",
         here, "DENY", SESSION_ID, "opens with \"fbrc.social-VQ: \"",
         "fbrc.social-VR: ⚙️ Do it"),
        ("own nonexistent web", "Use web VQ\n\nDo it.",
         os.path.join(here, "web-weaver", "VQ"), "DENY",
         SESSION_ID, "this session is working in"),
        ("own web by full name", "Use web-weaver VQ\n\nDo it.",
         os.path.join(here, "web-weaver", "VQ"), "DENY",
         SESSION_ID, "this session is working in"),
        ("unknown repository", "Use commonfabric-web VQ\n\nDo it.", here,
         "DENY", SESSION_ID, "does not open by naming a worktree"),
        ("path to nonexistent labs", "Use %s\n\nDo it."
         % gate.worktree_path("labs", labs), here, "ALLOW"),
        ("own nonexistent labs", "Use labs %s\n\nDo it." % labs,
         gate.worktree_path("labs", labs), "DENY",
         SESSION_ID, "this session is working in"),
        ("Codex range", "Use labs 42\n\nDo the thing.", here, "DENY",
         SESSION_ID, "reserved for Codex"),
        ("reserved 0, one digit", "Use labs 0\n\nDo the thing.", here, "DENY",
         SESSION_ID, "starts with 0"),
        ("reserved 0, two digits", "Use labs 04\n\nDo the thing.", here, "DENY",
         SESSION_ID, "starts with 0"),
        ("Antigravity range", "Use labs W1\n\nDo the thing.", here, "DENY",
         SESSION_ID, "reserved for Antigravity"),
        ("Antigravity, single letter", "Use labs Z\n\nDo the thing.", here,
         "DENY", SESSION_ID, "reserved for Antigravity"),
        ("Antigravity weaver", "Use ωX3\n\nDo the thing.", here, "DENY",
         SESSION_ID, "reserved for Antigravity"),
        ("Antigravity offer", "", here, "DENY", SESSION_ID,
         "reserved for Antigravity", "ωW2: ⚙️ Fix the gate",
         {"initiation": "offer"}),
        ("own worktree", "%s\n\nDo the thing." % use, path, "DENY",
         SESSION_ID, "this session is working in"),
        ("own worktree by path", "Use %s\n\nDo it." % path, path, "DENY",
         SESSION_ID, "this session is working in"),
        ("own worktree by uppercase path", "Use %s\n\nDo it." % path.upper(),
         path, "DENY", SESSION_ID, "this session is working in"),
        ("path to Codex labs",
         "Use %s\n\nDo it." % gate.worktree_path("labs", "42"), here, "DENY",
         SESSION_ID, "reserved for Codex"),
        ("path to Codex weaver",
         "Use ~/dev/commonfabric/weaver/1\n\nDo it.", here, "DENY",
         SESSION_ID, "reserved for Codex"),
        ("weaver name too long", "Use weaver FOO\n\nDo the thing.",
         here, "DENY"),
        ("weaver Codex range", "Use weaver 42\n\nDo the thing.", here, "DENY",
         SESSION_ID, "reserved for Codex"),
        ("weaver Codex, one digit", "Use ω4\n\nDo the thing.",
         here, "DENY", SESSION_ID, "reserved for Codex"),
        ("cfs Codex range", "Use ℂ3\n\nDo the thing.", here, "DENY",
         SESSION_ID, "reserved for Codex"),
        ("deno Codex range", "Use deno1\n\nDo the thing.", here, "DENY",
         SESSION_ID, "reserved for Codex"),
        ("other repository Codex range", "Use gvisor 12\n\nDo it.", here,
         "DENY", SESSION_ID, "reserved for Codex"),
        ("path to Codex deno", "Use ~/dev/denoland/1/cli\n\nDo it.", here,
         "DENY", SESSION_ID, "reserved for Codex"),

        ("own weaver worktree", "Use weaver %s\n\nDo the thing." % weaver,
         gate.worktree_path("weaver", weaver), "DENY",
         SESSION_ID, "this session is working in"),
        ("cfs name too long", "Use cfs foo\n\nDo the thing.",
         here, "DENY"),
        ("own cfs worktree", "Use cfs %s\n\nDo the thing." % cfs,
         gate.worktree_path("cfs", cfs), "DENY",
         SESSION_ID, "this session is working in"),
        ("infra plus prose", "Use INFRA%s for the gates\n\nDo it." % infra,
         here, "DENY"),
        ("waiver, no reason", "Do it.\n\nWorktree checks waived\n", here,
         "DENY"),
        ("nonexistent path", "Use ~/dev/nope-not-here\n\nDo it.", here, "DENY",
         SESSION_ID, "There is no directory"),

        ("title, list", "Use weaver %s\n\nDo it." % weaver, here, "ALLOW",
         SESSION_ID, "", "ℂ%s, ω%s: ⚙️ Do it" % (cfs, weaver)),
        ("title, lowercase identifier", "Use weaver %s\n\nDo it." % weaver,
         here, "ALLOW", SESSION_ID, "", "ω%s: ⚙️ Do it" % weaver.lower()),
        ("title, cfs identifier", "Use cfs %s\n\nDo it." % cfs, here,
         "ALLOW", SESSION_ID, "", "ℂ%s: ⚙️ Do it" % cfs),
        ("title, cfs former identifier", "Use cfs %s\n\nDo it." % cfs, here,
         "DENY", SESSION_ID, "opens with \"ℂ%s: \"" % cfs,
         "𝛌%s: ⚙️ Do it" % cfs),
        ("title, mark of no repository", "Use cfs %s\n\nDo it." % cfs, here,
         "DENY", SESSION_ID, "opens with \"ℂ%s: \"" % cfs,
         "ℭ%s: ⚙️ Do it" % cfs),
        ("title, pull request in list", "Use weaver %s\n\nDo it." % weaver,
         here, "ALLOW", SESSION_ID, "", "ω%s, #123: ⚙️ Do it" % weaver),
        ("title, list with prose", "Use weaver %s\n\nDo it." % weaver,
         here, "ALLOW", SESSION_ID, "", "ω%s, the gate: ⚙️ Do it" % weaver),
        ("title, bare code", "Use weaver %s\n\nDo it." % weaver, here, "DENY",
         SESSION_ID, "title must be a session title that opens with \"ω%s: \""
         % weaver, "%s: ⚙️ Do it" % weaver),
        ("title, list without it", "Use weaver %s\n\nDo it." % weaver, here,
         "DENY", SESSION_ID, "includes ω%s" % weaver,
         "ℂ%s, INFRA%s: ⚙️ Do it" % (cfs, infra)),
        ("title, path inside worktree", "Use %s/%s\n\nDo it."
         % (path, os.listdir(path)[0]), here, "DENY", SESSION_ID,
         "opens with \"%s: \"" % gate.identifier(kind, name), "⚙️ Do it"),
        ("title, path with no identifier", "Use ~/dev\n\nDo it.",
         here, "ALLOW", SESSION_ID, "", "⚙️ Tidy the tools"),
        ("title, waiver", "Do it.\n\nWorktree checks waived: a Codex repo.",
         here, "WAIVE", SESSION_ID, "", ""),
        ("empty title", "Use weaver %s\n\nDo it." % weaver, here, "DENY",
         SESSION_ID, "Its title is:\n\n  (empty)", ""),
        ("title without identifier", "Use weaver %s\n\nDo it." % weaver,
         here, "DENY", SESSION_ID, "Its title is:\n\n  ⚙️ Fix the gate",
         "⚙️ Fix the gate"),
        ("title, another worktree", "Use weaver %s\n\nDo it." % weaver, here,
         "DENY", SESSION_ID, "title must be", "ωZZ: ⚙️ Do it"),
        ("title, no state", "Use weaver %s\n\nDo it." % weaver, here, "ALLOW",
         SESSION_ID, "", "ω%s: Fix the gate" % weaver),
        ("title, identifier only", "Use weaver %s\n\nDo it." % weaver, here,
         "DENY", SESSION_ID, "title must be", "ω%s:" % weaver),
        ("title, identifier without colon", "Use weaver %s\n\nDo it."
         % weaver, here, "DENY", SESSION_ID, "title must be",
         "ω%s ⚙️ Fix the gate" % weaver),

        ("offer", "", here, "ALLOW", SESSION_ID, "",
         "ω%s: ⚙️ Fix the gate" % weaver, {"initiation": "offer"}),
        ("offer naming no worktree", "", here, "ALLOW", SESSION_ID, "",
         "Fix the gate", {"initiation": "offer"}),
        ("offer, Codex range", "", here, "DENY", SESSION_ID,
         "reserved for Codex", "ω4: ⚙️ Fix the gate", {"initiation": "offer"}),
        ("offer, own worktree", "", path, "DENY", SESSION_ID,
         "this session is working in",
         "%s: ⚙️ Fix the gate" % gate.identifier(kind, name),
         {"initiation": "offer"}),
        ("offer, own worktree second", "", path, "DENY", SESSION_ID,
         "this session is working in", "ω%s, %s: ⚙️ Fix the gate"
         % (weaver, gate.identifier(kind, name)), {"initiation": "offer"}),
        ("offer with a prompt", "Deflake the gates.\n", here, "DENY",
         SESSION_ID, "does not open by naming a worktree", "Fix the gate",
         {"initiation": "offer"}),
        ("proposal started by ID", "", here, "ALLOW", SESSION_ID, "", "",
         {"proposal_id": "task_ab12cd34"}),
        ("brief for an offer", "Use weaver %s\n\nDo it." % weaver, here,
         "ALLOW", SESSION_ID, "", "", {"proposal_id": "task_ab12cd34"}),
        ("brief for an offer, no worktree", "Deflake the gates.\n", here,
         "DENY", SESSION_ID, "does not open by naming a worktree", "",
         {"proposal_id": "task_ab12cd34"}),
        ("brief for an offer, own worktree", "%s\n\nDo it." % use, path,
         "DENY", SESSION_ID, "this session is working in", "",
         {"proposal_id": "task_ab12cd34"}),
        ("proposal started by ID, blank prompt", "\n", here, "ALLOW",
         SESSION_ID, "", "", {"proposal_id": "task_ab12cd34"}),
        ("brief with another worktree's title", "Use weaver %s\n\nDo it."
         % weaver, here, "DENY", SESSION_ID, "title must be",
         "ωZZ: ⚙️ Do it", {"proposal_id": "task_ab12cd34"}),
        ("proposal, no prompt", "", here, "DENY", SESSION_ID,
         "the prompt is empty", "", {"initiation": "own_initiative"}),
    ]

    for former, kind, name in (("loom", "cfs", cfs),
                               ("commonfabric-weaver", "weaver", weaver)):
        if not os.path.islink(os.path.join(here, former)):
            skipped.append("%s is not a symbolic link to the %s repository, so "
                           "paths through it are not checked."
                           % (os.path.join(here, former), kind))
            continue
        through = os.path.join(here, former, name)
        listed.append(("path through %s" % former, "Use %s\n\nDo it."
                       % through, here, "ALLOW"))
        listed.append(("own %s worktree through %s" % (kind, former),
                       "Use %s\n\nDo it." % gate.label(kind, name), through,
                       "DENY", SESSION_ID, "this session is working in"))

    dirty = next(((kind, name) for kind in gate.families()
                  for name in names_in(kind)
                  if gate.worktree_is_dirty(gate.worktree_path(kind, name))
                  and not held(sessions, kind, name)), None)
    if dirty:
        listed.append(("dirty worktree", "Use %s\n\nDo it." % gate.label(*dirty),
                       here, "DENY", SESSION_ID, "uncommitted changes"))
    else:
        skipped.append("No worktree has uncommitted changes without also "
                       "being held, so that denial is not checked.")

    for kind in ("labs", "weaver", "cfs", "deno"):
        found = held_by_title(sessions, kind)
        if found is None:
            skipped.append("No live session's title names a %s worktree that "
                           "no session was started in, so holding a %s "
                           "worktree by title is not checked." % (kind, kind))
            continue
        holder, name = found
        prompt = "Use %s\n\nDo it." % gate.label(kind, name)
        listed.append(("%s held by a title" % kind, prompt, here, "DENY",
                       SESSION_ID, "in use by the"))
        listed.append(("own %s by title" % kind, prompt, here, "DENY", holder,
                       "this session is working in"))
        listed.append(("path held by a %s title" % kind, "Use %s\n\nDo it."
                       % gate.worktree_path(kind, name), here, "DENY",
                       SESSION_ID, "in use by the"))
    # The gate names the first live session that holds a worktree, so the
    # case needs a worktree whose first holder is a Codex thread.
    codex = next(((session.title, kind, name) for session in sessions
                  if session.description == "Codex thread"
                  for kind, name in sorted(gate.title_worktrees(session.title))
                  if name != gate.MAIN and gate.code_harness(name) == "claude"
                  and next(other for other in sessions if gate.holds(
                      other, kind, name, gate.worktree_path(kind, name)))
                  is session),
                 None)
    if codex:
        title, kind, name = codex
        listed.append(("held by a Codex thread", "Use %s\n\nDo it."
                       % gate.label(kind, name), here, "DENY", SESSION_ID,
                       "in use by the Codex thread \"%s\"" % title))
    else:
        skipped.append("No Codex thread's title names a worktree outside "
                       "the Codex ranges that no session listed before it "
                       "holds, so holding one by a Codex thread is not "
                       "checked.")
    return listed, skipped


def main():
    wrong = 0
    for repository in sorted(gate.COMMONFABRIC_REPOSITORIES):
        good = os.path.isdir(os.path.join(gate.COMMONFABRIC, repository, "root"))
        wrong += 0 if good else 1
        print("%-4s table entry %s has a main worktree"
              % ("ok" if good else "FAIL", repository))
    for title, expected in TITLES:
        found = gate.title_worktrees(title)
        good = found == expected
        wrong += 0 if good else 1
        print("%-4s title %-38r -> %s" % ("ok" if good else "FAIL", title,
                                          sorted(found)))
    print()

    for label, sessions, caller, proposal, expected in AWAITING:
        found = gate.awaiting_brief(sessions, caller, proposal,
                                    lambda s: RECORDS.get(s.host, {}))
        good = (found is sessions[0]) == expected
        wrong += 0 if good else 1
        print("%-4s awaiting brief, %-26s -> %s"
              % ("ok" if good else "FAIL", label, found is not None))
    good = app_records_read()
    wrong += 0 if good else 1
    print("%-4s app records that cannot be read count as none"
          % ("ok" if good else "FAIL"))
    for label, sessions, prompt, expected, phrase in BRIEFS:
        decision, detail = brief(sessions, prompt)
        good = decision == expected and phrase in detail
        wrong += 0 if good else 1
        print("%-4s brief %-32s -> %-6s %s"
              % ("ok" if good else "FAIL", label, decision,
                 detail.replace("\n", " ")[:80]))
    for label, good, detail in instance_cases():
        wrong += 0 if good else 1
        print("%-4s instance, %-35s -> %s" % (
            "ok" if good else "FAIL", label, detail.replace("\n", " ")[:80]))
    for label, good, detail in main_worktree_cases():
        wrong += 0 if good else 1
        print("%-4s main worktree, %-30s -> %s" % (
            "ok" if good else "FAIL", label,
            str(detail).replace("\n", " ")[:80]))
    for label, good, detail in card_cases():
        wrong += 0 if good else 1
        print("%-4s card, %-39s -> %s" % ("ok" if good else "FAIL", label,
                                          detail.replace("\n", " ")[:80]))
    good = card_file_denies()
    wrong += 0 if good else 1
    print("%-4s a card on disk denies its worktree to another session"
          % ("ok" if good else "FAIL"))
    good = cards_read()
    wrong += 0 if good else 1
    print("%-4s cards that have expired or belong to archived sessions are "
          "left out" % ("ok" if good else "FAIL"))
    good = codex_threads_read()
    wrong += 0 if good else 1
    print("%-4s Codex threads that hold worktrees leave out subagents' threads"
          % ("ok" if good else "FAIL"))
    good = antigravity_conversations_read()
    wrong += 0 if good else 1
    print("%-4s Antigravity conversations that hold worktrees leave out archived and subagent ones"
          % ("ok" if good else "FAIL"))
    good = paths_through_linked_home()
    wrong += 0 if good else 1
    print("%-4s paths through a linked home directory name their worktrees"
          % ("ok" if good else "FAIL"))
    print()

    for prompt in ("Use weaver 42\n", "Use labs 42\n", "Frobnicate\n"):
        good = refers_without_quoting(prompt)
        wrong += 0 if good else 1
        print("%-4s denial of %-28r refers to %s without quoting it"
              % ("ok" if good else "FAIL", prompt, gate.INSTRUCTIONS))
    print()

    listed, skipped = cases(survey())
    for label, prompt, cwd, expected, *extra in listed:
        session_id, phrase, title, further = (
            extra + [SESSION_ID, "", None, None][len(extra):])
        decision, detail = run(prompt, cwd, session_id, title, further)
        good = decision == expected and phrase in detail
        wrong += 0 if good else 1
        print("%-4s %-24s -> %-6s %s"
              % ("ok" if good else "FAIL", label, decision,
                 detail.replace("\n", " ")[:100]))
    for sentence in skipped:
        print("skip %s" % sentence)
    print("\n%d case(s) decided wrongly, %d skipped" % (wrong, len(skipped)))
    return 1 if wrong else 0


sys.exit(main())
