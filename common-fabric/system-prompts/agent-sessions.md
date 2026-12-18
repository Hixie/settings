# agent-sessions

`~/bin/agent-sessions` answers questions about the Claude, Codex, and Antigravity sessions on this machine from the
files those programs keep on disk, in one command, without the desktop app's session-management tools. Use it to
find which session holds a worktree, what state a session is in, which sessions are stacked on which, what
permission mode another session is in, where a session's transcript is, what a session and its user said to each
other, which sessions mentioned something, which worktrees no session uses, and which sessions to wake up. Its
`check` command also finds git repositories whose automatic maintenance has stopped because of a stale lock, and
repositories that a filtered fetch turned into partial clones. It changes nothing but its own cache.

```sh
agent-sessions                         # one line per current session
agent-sessions list --harness codex    # only Codex threads
agent-sessions list --include-archived --grep 'jinja|terraform'
agent-sessions show --worktree VB      # the sessions that claim labs VB
agent-sessions show --session 8eb1a0c3 # a session, by its ID or the start of it
agent-sessions show --all --state 📚   # everything about each stacked session
agent-sessions search 'prune.*cache'   # the sessions whose messages mention it
agent-sessions transcript --session 8eb1a0c3 --last 20 --width 2000  # what it said
agent-sessions transcript --all --harness claude --since 2026-12-09 --width 500
agent-sessions worktrees               # each claimed worktree and its holders
agent-sessions check                   # conflicting claims, stale git locks, partial clones
agent-sessions free labs               # labs worktrees that no session uses
agent-sessions wake                    # sessions to wake up or tell to reorient
agent-sessions graph --mermaid         # which sessions are stacked on which
```

Every command takes `--json`, which prints the same facts as JSON. `list`, `show` and `transcript` also take
`--include-archived`, which includes archived sessions and threads, and `--include-untitled`, which includes
Codex threads without a title that are not archived. These options can go before or after the command's name.

Each session runs in a harness: `claude-desktop` for a Claude session the desktop app started, whose ID starts with
`local_`; `claude-cli` for a Claude session started from a terminal, whose ID is its Claude Code session's; `codex`
for a Codex thread; and `antigravity` for an Antigravity conversation. Output names each session by its harness and
ID, as in `claude-desktop local_8eb1a0c3-…`, and puts its title in quotation marks. `list`, `show`, `transcript`,
`search`, `free` and `wake` take `--harness`, which keeps only that harness; `--harness claude` stands for both of
Claude's, and the option can be given more than once.

## Commands

`list` (the default) prints one line per session, ordered by harness, status and title: its status, harness, ID,
title, and, where it has them, its permission mode and model. `--state`, `--mode`, `--grep` and `--harness` narrow
the list. `--grep` takes a regular expression and matches it, ignoring case, against the session's title, its
earlier titles, the desktop app's summary of its last turn, and a Codex thread's first message. With `--json`,
each session's `cliSessionId` is the ID of the Claude Code session that runs it now, or last ran it, which names its
transcript; it is null when there is none, as for a Codex thread or Antigravity conversation.

`show` prints everything the tool knows about each session that a name picks out, or, with `--all`, about each
session that `list` prints when given the same options. It takes the same options as `list`, which narrow the
sessions that the names pick out as they narrow the list. There are two kinds of name:

- `--session ID`: a session's ID, or the start of one: a Claude desktop session's ID (with or without `local_`),
  the ID of any Claude Code session that ran it, which names its transcript file, a Codex thread's ID, or an
  Antigravity conversation's ID;
- `--worktree WORKTREE`: a worktree, written as its identifier (`VB`, `ωLF`, `ℂEJ`, `INFRAE0`, `deno1`, `specs-CF`,
  `contraptions`, `fishfood`, or, for a main worktree, the repository's name, such as `labs`), as `labs VB`, or as a
  path, which picks out the sessions that claim the worktree and the sessions stacked on it.

Each option can be given more than once, and `show` prints every session that any of the names picks out, in the
order `list` would print them. `--all` cannot be given with names. A name picks out only the sessions that `list`
would print, so with `--harness claude` a Codex thread's ID picks out none, and an archived session's ID picks out
none without `--include-archived`. `show` exits with status 1, after printing what it found, if a name picks out
none. The facts include the session's permission mode, model, working directory, process ID and status, the session that
started it, its earlier titles, its pending cards, the desktop app's summary of its last turn, the paths of its
transcripts, and how its last turn ended (see `wake`).

`search REGEX` lists the sessions, archived ones included, in whose messages a regular expression matches, ignoring
case. The messages are those that a person typed into the session, including those typed while the session was
working, and those that the session's agent wrote; tool results, notifications, hook feedback, system reminders,
summaries of compacted conversations, and messages from other sessions, from programs such as `send-pr` that send
messages the way sessions do, and from subagents are left out. A Claude desktop session that restarted has a
transcript for each Claude Code session that ran it, and each transcript repeats the records of the ones before it;
a repeated message counts once. Each line gives the time of the newest match, the session's status, the session,
the number of its messages that match, and the text around the newest match. Put the alternatives in one pattern
rather than searching once for each: other wordings, as in
`remov\w* .{0,20}variables|variables .{0,30}(deleted|obsolete)`, and several things at once, as in
`pull/(8535|8566|8555)`. A pattern matches words, not meanings, so think of the words the session would have used.
It lists the 20 sessions with the newest matches; `--limit N` changes that, and `--limit 0` lists them all. It
searches the transcripts of every session this tool knows of in seconds, with ripgrep (`rg`) finding the lines that
could match, so it needs ripgrep.

`transcript` prints what sessions, their users and other sessions said to each other, as plain text. It picks the
sessions exactly as `show` does, with the same names, `--all` and other options, and exits with status 1 in the
same way. For each session, it prints the session's title and name on a line of their own, then the session's
messages, oldest first, or `no messages`. A Claude desktop session's transcripts from before each restart are read
too. Each message starts with a line giving its time in UTC and who said it:

- `user`: a message that a person typed into the session;
- `agent`: a message that the session's agent wrote;
- `from SENDER`: a message from another session, or from a program such as `send-pr` that sends messages the way
  sessions do;
- `agent to SESSION`: a message the agent sent to another session, with `SendMessage`, Claude's or Antigravity's
  `send_message` tool, or Codex's `send_message_to_thread`, unless the tool reported that it failed;
- `agent started a session`: a session the agent started, with the title and brief (or prompt file path) it gave
  (including via `antigravity-session start`), or the ID of the card proposing a session that it started;
- `agent proposed a session`: a card on which the agent proposed a session, with the title and brief it gave.

SENDER and SESSION are what the transcript names the other side by: a session's ID where it gives one, and otherwise
its socket (`uds:/tmp/cc-socks/…`), the name it goes by in `SendMessage`, or the program's name. A session this
tool knows is shown with its title, as elsewhere. One record of a Claude transcript can hold several messages from
other sessions; each is shown on its own.

`user` and `agent` are the messages that `search` searches. The other kinds are what `search` leaves out as messages
from other sessions and programs, and what the agent sent to other sessions; they show how sessions relate. The
transcript leaves out everything else that `search` leaves out, including reports from subagents, messages the
agent sent to continue a subagent (named by its ID, or by the name the session gave it when it started it), and the
agent's other tool calls. It removes system reminders from a message that has other text; `search` does not search
those reminders either. The tool knows of no Codex tool that starts a thread, so a Codex thread has no `started` or
`proposed` messages.

- `--since TIME` keeps the messages from an ISO 8601 date or time on, such as `2026-12-09` or `2026-12-09T18:00`,
  in UTC unless the time says otherwise, as in `2026-12-09T10:00-08:00`.
- `--last N` keeps each session's last N messages, after `--since`.
- `--width CHARACTERS` cuts each message to that many characters, and ends a message it cut with `…`.

With `--json`, it prints a list with an object for each session: its `harness`, `id` and `title`, the paths of its
`transcripts`, and its `messages`. Each message is an object with its `time` as the transcript gives it, its `kind`
(`user`, `agent`, `received`, `sent`, `started` or `proposed`), the other `session` for `received` and `sent`, named
as in the text but without a title (null for the other kinds and for a message that names no sender), and its
`text`.

`worktrees` prints each worktree that a session claims or a pending card names, its path, whether it exists, which
sessions hold it, which sessions with no running process claim it, which cards name it, and which sessions are
stacked on it. Name worktrees to print only those, whether or not a session claims them.

`check` prints what is wrong with the sessions' claims on worktrees and with the repositories under `~/dev`, and
exits with status 1 when there is anything:

- `conflict`: two or more sessions hold the same worktree.
- `card-conflict`: a pending card names a worktree that a session claims or that another session's pending
  card names.
- `missing`: a session claims a worktree whose directory does not exist.
- `unguarded`: the only sessions that claim a worktree have no running process. The spawn gate does not count such
  sessions, so it would let a new session take the worktree.
- `unheld-base`: a session is stacked on a worktree that no session claims.
- `finished-base`: a session is stacked on a worktree whose sessions have all finished: their work has merged (🪻),
  or they had nothing to merge (🫖).
- `main-base`: a session is stacked on a main worktree, where no session has work to wait for.
- `lost-folder`: a Claude session that is not archived works in a folder that no longer exists. The app refuses to
  deliver messages to it.
- `unlisted-base`: a session's state is 📚, but its title lists no worktree it is stacked on.
- `unrecognised`: a title lists something that is neither a worktree identifier nor a pull request number such as
  `#12`, for example `𝛌G3`, so the spawn gate does not count it.
- `stale-lock`: a repository's `.git/objects/maintenance.lock` exists and no process has it open. The line gives the
  lock's path and how long ago it was last changed. A running `git maintenance` keeps its lock open, so a lock that
  no process has open was left behind when a run crashed or was killed. While it exists, the maintenance that `git
  commit`, `git fetch` and similar commands start in the background does nothing and reports nothing, so loose
  objects pile up and git slows down. The global instructions' rule against running `git gc` by hand says what to
  do about it. `check` looks in each directory under `~/dev` that has a `.git` directory, without looking inside
  working trees, and asks `lsof` whether a process has the lock open. A lock that is removed or replaced while
  `check` looks at it is not reported.
- `unchecked-lock`: a repository's maintenance lock exists, but `lsof` reported an error, so `check` cannot tell
  whether it is stale. The line gives the lock's path and the error.
- `partial-clone`: a repository is marked as a partial clone, one that may lack objects and expects to fetch them
  later from a remote. A fetch with `--filter`, such as `git fetch --filter=blob:none upstream`, marks it so: it sets
  `remote.<name>.promisor` and `remote.<name>.partialclonefilter` in the repository's config, and writes a
  `.promisor` file beside each pack it fetches. `check` also reports `extensions.partialclone`, an older form of the
  same setting. A remote's `promisor` setting that is false (including one with an empty value), and settings that
  come from the environment rather than a config file, are not reported. While the settings remain, every fetch from
  that remote into the repository, including those of the other sessions that share it, leaves out what the filter
  excludes, and `git fsck` does not report the missing objects. While a pack has a `.promisor` file, git never
  removes the objects in it, even with `git gc --prune=now`. The line lists each setting, with the config file that
  holds it, and how many packs have a `.promisor` file. It then lists the commands that make the repository complete
  again. `check` looks at the same repositories as for `stale-lock`.
- `unchecked-config`: git cannot read a repository's config, so `check` cannot tell whether it is a partial clone.
  The line gives the repository and git's error.

A repository's main worktree is reported only as `missing` or `main-base`, since any number of sessions can read it at
once.

`free REPOSITORY` prints the worktrees of a repository that no session uses: no current session claims them or is
stacked on them, no pending card names them, they have no uncommitted changes, and the commit they have checked out
is on the repository's main branch, as last fetched (upstream's when the repository has an upstream remote, origin's
otherwise). Those are the worktrees that can be cleaned up or given to a new session. Codes starting with `0` are
reserved and never returned. `--harness claude` keeps only the codes set aside for Claude (`A` to `V`), `--harness
codex` only those for Codex (`1` to `9`), and `--harness antigravity` only those for Antigravity (`W` to `Z`).
`--prefix X` keeps only the codes that start with X, which is one or two letters or digits. Use it to choose within
the range of codes that a repository's own rules set aside for a kind of work: `free labs --prefix B` lists only B0
to BZ, the labs worktrees for follow-up work, and `free weaver --prefix F` only F0 to FZ, the weaver worktrees for
flaky tests. `free` knows nothing of those rules itself. `--unlanded` adds the worktrees whose commit is not on
main, which may hold work that has not landed, or work that landed as a squashed commit.

When `--prefix X` is given and none of the worktrees it lists is on main, `free` also suggests a worktree that does not
exist yet, which can be given to a new session to create: the first two-character code in base 36 order that starts
with X, is set aside for the harness given (any harness, without `--harness`), has no directory, is not listed by git
as a worktree of the repository, and that no session claims or is stacked on and no pending card names. The text line
for it ends with
`(does not exist yet)`. In JSON, its `exists` is false, and its `branch` and `landed` are null. Every other worktree
has `exists` true. `free` exits with an error when it needs git's list of worktrees and git cannot give it.

`wake` does the reading that [the waking-up instructions](wake_up.md) ask for when someone says to wake everyone
up. It lists the current sessions, those that `list` prints without `--include-archived` or `--include-untitled`,
whose last turn was interrupted (`wake`), and those whose last turn was not interrupted and that have been idle for
more than 12 hours (`reorient`). Each line of a Claude session gives its permission mode, which must match the
sender's own before a Claude session sends it a message. A session whose last turn cannot be read, usually because
it has no transcript, is listed as `unknown`. A Claude session whose folder no longer exists is listed as
`unreachable`, since the app does not deliver messages to it. A session that is working is left out: a Claude
session whose process says it is busy, a Codex thread whose turn has not ended and started after the oldest
running Codex process, or an Antigravity conversation whose database status is running or not idle.

- `--idle HOURS` changes how long a session must have been idle to be told to reorient.
- When neither `--state` nor `--skip-state` is given, paused sessions (⏸️) and the relay hub (🛰️) are left
  out. `--state STATE` keeps only the sessions in the states it names. `--skip-state STATE` leaves out the
  sessions in the states it names, and with no states leaves out none. Each takes several states after it, or
  can be given more than once.
- `--harness` keeps only the sessions in that harness.
- `--sender-mode MODE` names the permission mode of the session that will send the messages. Each session in a
  higher mode is marked "lower it to MODE first", and its `lowerTo` in JSON is MODE rather than null. The modes,
  lowest first, are `plan`, `default`, `acceptEdits`, `auto` and `bypassPermissions`.

A Claude session's last turn was interrupted when its transcript ends without a reply that finished: with an API
error such as a usage limit, a reply cut short, a tool call or tool result with no reply, a message with no reply,
or a message queued for the session and never delivered. It was also interrupted when a background task, subagent
or monitor that the session started was killed, as an app restart kills every task still running, unless the
session stopped the task itself or its state says its work has finished (🪻 or 🫖). A turn that someone stopped was
not interrupted. Messages that need no reply do not count as messages with no reply: commands someone ran in the
session's shell, local slash commands and their output, messages made only of system reminders, and notifications
about tasks that had already ended or handed back. A Codex thread's last turn was interrupted when it started and
never ended, and no Codex process now running started before it. Codex records a turn that someone stopped as
aborted, and also every turn still running when it quits; a turn aborted within a second of another thread's last
change was cut off by a quit, and was interrupted. An Antigravity conversation's last turn was interrupted when the
database marks it killed, or when its transcript ends on a `USER_INPUT` or peer `SYSTEM_MESSAGE` with no reply, on
a `PLANNER_RESPONSE` with tool calls and no following reply, or on an unfinished `PLANNER_RESPONSE`.

`graph` prints each stacked session with the sessions that claim the worktrees it is stacked on. `--mermaid` prints
the same as a Mermaid flowchart.

## Sessions and their status

A session's title takes the form `WORKTREES: STATE SUMMARY`. WORKTREES is a comma-separated list of the worktrees
the session holds. STATE is an emoji. A session whose work is stacked on work in other worktrees has the state
`📚 (WORKTREES)`, listing those worktrees. States are read and compared without U+FE0F VARIATION SELECTOR-16, so
`⏸` and `⏸️` are the same state, both in titles and in the states `--state` and `--skip-state` name, and JSON
gives each state without it.

Each session has one status:

- `running`: a Claude session whose Claude Code process is running.
- `dormant`: a Claude session that has not been archived but has no running process, for example after the desktop
  app stopped it to make room.
- `open`: a Codex thread or Antigravity conversation that has a title and has not been archived.
- `untitled`: a Codex thread or Antigravity conversation that has no title and has not been archived.
- `archived`: an archived Claude session, Codex thread, or Antigravity conversation.

A session holds a worktree when its title lists the worktree or its working directory is inside the worktree, and
it is running or open. These are the rules of the hook that guards session spawning,
`~/.claude/hooks/spawn-task-gate.py`. agent-sessions loads that hook's code and uses its functions to read titles,
name worktrees, and decide who holds what, so the two cannot disagree. Dormant sessions are listed apart, because
the hook does not count them. Codex subagent threads are left out, as the hook leaves them out.

A pending card is a card on which a Claude desktop session proposes a new session and which awaits an answer. It
names the worktrees that the title it gives the new session lists. The desktop app keeps a session's cards in the
`backgroundTaskSuggestions` list in its file for the session, and drops a card from the list once it is answered.
Cards of archived sessions and cards that have expired are not pending. The spawn gate counts the same cards when a
session is proposed, except the proposing session's own. `worktrees` shows which cards name a worktree; `show
--worktree` does not.

A repository's main worktree, the one in its `root` directory, is named by the repository's name (`specs`, `deno`) or
by another name the repository goes by (`web`), ignoring case. A title that starts with such a name and a colon, as in
`Infra: red main`, counts as naming the main worktree.

## Where the data comes from

- The desktop app keeps one file per Claude session, `local_<id>.json`, in
  `~/Library/Application Support/Claude/claude-code-sessions/<account>/<org>/`, where each of `<account>` and
  `<org>` is a UUID. Directories beside `<org>` whose names go on past the UUID, such as `<org>.superseded.XXXXXX`
  and `<org>.before-recover.XXXXXXXX`, hold old copies of those files, and are not read.
- Claude Code keeps a file per running process in `~/.claude/sessions/`, naming the process, its status, and the
  desktop app's ID for its session.
- Claude Code's transcripts are in `~/.claude/projects/*/<id>.jsonl`, named after the Claude Code session ID,
  which the desktop app's file records as `cliSessionId` (and `priorCliSessionIds` after a restart).
- Codex keeps its threads in the `threads` table of `~/.codex/state_<n>.sqlite`, with the path of each thread's
  transcript. Codex compresses the transcripts of older threads with zstd, adding `.zst` to that path; the tool
  reads either. `search` has ripgrep decompress them, which needs the `zstd` command; without it, a search whose
  sessions include such a transcript fails.
- Antigravity keeps its conversations in the `conversation_summaries` and `conversations_fts` tables of
  `~/.gemini/antigravity/conversation_summaries.db`, each conversation's annotations in
  `~/.gemini/antigravity/annotations/<id>.pbtxt` (where `antigravity-session start` records `spawned-by:<id>` tags
  that `show` reports as `spawnedFrom`), and each conversation's transcript in
  `~/.gemini/antigravity/brain/<id>/.system_generated/logs/transcript.jsonl`. Subagent conversations
  (`nesting_depth > 0`) are left out, as the spawn gate leaves them out.

The desktop app's files total about 250 MB, almost all of it the configuration of remote tool servers. The tool
keeps the fields it uses in `~/Library/Caches/agent-sessions/desktop.json`, and reads a file again only when its
modification time or size has changed. To judge a last turn, it reads the end of the transcript, and finds the
lines anywhere in it that start or end tasks without decoding the rest.

## Cases

`common-fabric/shell/tests/agent-sessions-cases.py` in the settings repository builds a made-up home directory with
sessions, transcripts, worktrees, and a Codex database, and runs agent-sessions against it. It uses the spawn gate
from the same checkout, so it fails if the gate changes in a way agent-sessions does not follow.
