# worktree-buttons

A Claude Code mod that shows, above the prompt, a button for each worktree
named in the session title. The title has the shape `WORKTREES: STATE SUMMARY`,
where WORKTREES is a comma-separated list of worktree identifiers (as
`~/bin/l` understands them) and STATE is the session's state emoji.

Each worktree's button is labeled with its identifier followed by what a press
does.
N is the number of commits on the worktree's branch that are not on the main
branch (the commits `logs` marks with a `+`), and #P is the number of the
branch's pull request. Commands run in a new iTerm2 window, as described
below.

| Pull request | State | N | Label | A press |
|--|--|--|--|--|
| any | any | 0 | `D0: OPEN WORKTREE` | runs `cd WORKTREE && l` |
| none | any | 1 | `D0: REVIEW` | runs `cd WORKTREE && c --separate` |
| none | any | >1 | `D0: REVIEW (N commits)`, `SQUASH` | runs `cd WORKTREE && c --separate`; SQUASH sends the session "squash" or "squash D0" |
| listed | not ✅ | >0 | `D0: OPEN PR #P` | opens the pull request with `open` |
| listed | ✅ | 1 | `D0: MERGE REVIEW (PR #P)` | runs `cd WORKTREE && c` |
| listed | ✅ | >1 | `D0: MERGE REVIEW (PR #P)`, `NEW (N-1 commit[s])`, `ALL` | runs `cd WORKTREE && c A..Z --separate`; NEW runs `cd WORKTREE && c B..Z`; ALL runs `cd WORKTREE && d` |

A, B, and Z are the oldest, second-oldest, and newest of the N commits. MERGE
REVIEW shows the only commit or, when N is more than 1, all N commits one at a
time. When N is more than 1, a dim `NEW` button beside it shows the commits
after the oldest one together, and a dim `ALL` button after that shows the
combined diff of the branch since it left the main branch, without the main
branch's changes that the branch has merged. That diff, from `d`, leaves out
changes in the amount of whitespace. Without a pull request and with more than
one commit, a dim `SQUASH` button beside REVIEW sends the session the message
"squash", as if typed at the prompt. A worktree with no commits of its own
offers OPEN WORKTREE whatever pull request is listed for its branch.

When merging the N commits into the main branch would conflict, every row of
the table above except OPEN WORKTREE also has a dim `REBASE` button, after any
other dim button, which sends the session the message "rebase".

When the band shows more than one worktree, the messages SQUASH and REBASE
send name the worktree whose button was pressed, as in "squash D0", so that
the session's agent acts on that worktree alone. Identifiers that are skipped,
as described below, do not count.

SQUASH and REBASE submit their message with `consent`, from within the
press's handler, so the engine counts the turn it starts as the person's own,
as it would a typed message. The desktop app does not: it counts only what
its own prompt box sent as the person's, so such a turn cannot do what the app
allows only the person's own turn to do, such as start a session.

The mod finds out whether the merge would conflict with
`git merge-tree --write-tree --quiet`, which merges the branch into the main
branch without touching the worktree. It exits with status 1 and prints
nothing when the merge conflicts. Any other failure, including status 1 with a
message, is shown as an error in place of the worktree's buttons, as described
below.

The pull request comes from `~/.cache/github-prs.tsv`, which
`~/dev/contraptions/github-hookbar` keeps up to date. The mod reads it with
`lockf -kn`, which holds a `flock(2)` lock on the file while `cat` reads it,
the same lock github-hookbar holds while it rewrites the file. A line about a
pull request holds a GitHub repository as `owner/name`, a branch name, and a
pull request number, separated by tabs. Other lines are skipped. A line matches
a worktree when its branch is the worktree's branch and its repository is the
GitHub repository of the worktree's `upstream` remote, or of its `origin`
remote when there is no `upstream`. When several lines match, the highest
number wins.

A title that starts with an emoji, such as `💬 Fix: a bug`, has no worktree
list, and neither does a title whose text after the first `: ` does not start
with an emoji, such as `PR: fix flake`. Emoji here, and as states below, are
pictographic emoji, with any skin tone or other pictographic emoji joined to
them; flags and keycaps are not. An identifier that `~/bin/l` would
reject is skipped, and so is a second identifier for a folder already listed.
A worktree whose folder does not exist, such as one deleted before the title
was updated, is shown as dim `D0: FOLDER MISSING` text instead of a button. A
worktree that cannot be inspected for another reason, for example because its
main branch was never fetched, is shown with the error instead of a button.
The mod runs its commands in `/` or in the worktree's folder, never in the
session's working directory, so a session whose own worktree has been deleted
still shows the other worktrees' buttons. A folder that exists but is not a
git checkout, such as `~/dev/commonfabric/dogfood` (the identifier `dogfood`),
which holds two clones, has no commits of its own, so it offers OPEN WORKTREE.

The title comes from the desktop app's record of the session, which the mod
asks for with `get_session`. The app writes that record to a file in
`~/Library/Application Support/Claude/claude-code-sessions/` only about four
seconds after the title is set, so the file is read only until the app's MCP
servers connect, as when the session starts. The buttons are
worked out again when the session starts, even with no window attached, when a
desktop window attaches to it, when a turn ends, when the session title is set
by a tool call, and after a button is pressed. A press does what the button
showed when it was drawn.

While the buttons are being worked out, which runs git in each worktree and
reads the pull request table, the band shows a spinner labeled `Checking
worktrees` in place of the buttons, including the dim text of a press that has
not finished. That happens each time the buttons are worked out again, so
the buttons are gone until git and the table have answered. The mod draws the
spinner with the `Progress` element, which the test kit draws on the terminal
and the desktop as the label followed by a dim `Running…`. A title without
worktrees never shows the spinner, because the mod decides there is nothing to
show before it does any of that work. When refreshes overlap, only the newest
one changes the band.

Until a press finishes, the band shows dim text in place of the button, so the
button cannot be pressed again, and a press that arrives before the band has
redrawn, such as the second click of a double click, does nothing. The text is the button's label followed by
`(running)` for a command. For a message such as SQUASH or REBASE, it is
followed by `(sending)`, or by `(sent when this turn ends)` while the session
is working, because a message from the mod reaches the session only once it is
idle.

A press that runs a command has `osascript` tell iTerm2 to open a new window
with the default profile, give it the position and size of the frontmost
iTerm2 window, if there is one, and come forward. When iTerm2 is not running,
the script launches it, and iTerm2 may also open its own first window. iTerm2
then types Ctrl-U and the command into the new window's shell. Ctrl-U erases
anything typed there before it, such as a key pressed in iTerm2 after the
window opened but before the command arrived. Before the shell's line editor
starts, the terminal itself erases the line on Ctrl-U; after, the line editor
does. A command that runs in a worktree first changes to the worktree's
folder, and runs only if that succeeds. A toast says why when `osascript`
fails. The first press makes macOS ask once whether Claude may control iTerm2.

OPEN WORKTREE leaves the window open, with its shell in the worktree's folder
below the output of `l`. Every other command is typed as
`unset HISTFILE && COMMAND && exit`. When the command succeeds, the shell
exits, and the window closes, as the default profile closes a window whose
session ends. When the command fails, the shell stays at its prompt below the
command's output, and saves no history when it ends, so no later shell finds a
line that ends with `exit` in its history. That holds only while the
`inc_append_history` and `share_history` options are off, as they are now;
either would write the line to the history file before `unset HISTFILE` runs.

The command is typed rather than given to iTerm2 as the window's command.
iTerm2 splits a window's command into words more than once, interpreting
quotes and backslashes each time, and turns `\n`, `\t`, `\a`, and `\r` into
control characters, so a quoted folder name with spaces or quotes in it does
not reach the shell intact. A typed command reaches an interactive shell, with
the functions from `~/.zshrc`, such as `l`.

## Topic buttons

After the worktrees' buttons, the band shows a button for each topic on the
team's topics board that the agent names, such as `top/1234`, labeled with
that name. A press runs `l top/1234` in a new iTerm2 window in the same way,
which opens the topics board in the terminal with that topic showing. The
buttons are in the order the topics are first named. A name counts only as a
whole word, so `stop/7` and `top/9x` do not. The topic buttons are worked out
whenever the worktree buttons are, and they show even when the title names no
worktrees.

The mod reads the newest 4096 entries of the conversation with
`$.session.messages()` and looks only at the text of its assistant messages:
what the main agent wrote, which is what the person reads. It does not look at
tool calls, their results, or user messages. A user message can hold text the
engine adds, such as a subagent's report or the instructions of a skill, and
the entries `$.session.messages()` returns do not say which user messages the
person typed. So a topics board listing that an agent or a subagent reads adds
a button only for the topics the agent goes on to name, and a topic that only
the person names has no button.

## Context gauge

At the right of the band, the mod shows how full the main conversation's
context window is, even when there are no buttons. From left to right, the
gauge holds:

- The room left, such as `291k left`: the tokens that can still be added before
  the conversation is compacted or, when automatic compaction is off, before the
  window is full. It is green while less than 60% of that limit is used, amber
  from there, and red from 85%.
- A bar as long as the window. What is used comes first, with a color for each
  of the categories that `/context` lists: dark gray for system tools, teal for
  MCP tools, orange for memory files, yellow for skills, purple for messages,
  and so on. The pale part is free, and the gray end is what is kept for
  compaction.
- A column for each agent that has not finished, filled as far as its own window
  is, in the same green, amber, and red. The ten fullest are shown.

While the pointer is on the bar or the columns, a tooltip gives the figures: the model, the
tokens used, the limit, the tokens added since the first request of the latest
turn (or since that turn compacted the conversation), how much of the last request came from the prompt cache, each
category, tool schemas that are not loaded, the agents, the five largest memory
files, MCP servers, custom agents, and skills, and how many of each are loaded.
On a part of the bar, the tooltip starts with that part's own figures. On an
agent's column, it gives that agent's figures alone.

The desktop app draws the room left as text, in the theme's colors, and the bar
and the columns as an SVG, in which the mod cannot use the theme's colors, so
`hooks/context.tsx` lists colors that can be told from both a light and a dark
background. The room left is not part of the SVG so that the gauge's box is no
wider than what it draws, which keeps it centered over the compaction line
described below. An SVG in the band can have a tooltip, while
a card drawn with `Box` would be cut at the band's edge. VS Code and the mobile
apps draw the SVG without the tooltip. A terminal draws no SVG, so it shows
text such as `context 24% full, 127k left`, in the same green, amber, and red. That
percentage, like the colors, is of the limit rather than of the window.

The figures come from `$.session.usage({ breakdown: 'summary' })`, which
estimates without sending a request, and `$.agent.list()`. They are read again
when the session starts, when a request to the model is about to be sent (the
main conversation's or an agent's), when an agent reports back, when the engine
measures the session, as it does after each turn of the main conversation, and
after a slash command. The gauge is absent until the engine
has figures, and shows the error when they cannot be read.

When the band is narrow, the gauge and the line under it keep their width, and
the buttons wrap onto more lines instead. An error in their place gives way to
the buttons, and is cut short.

## Compaction rounds

Once the main conversation has been compacted, the band shows a dim button
under the context gauge, centered with it, labeled such as
`round 3   VIEW SUMMARY`, where the number is one more than how many times the
conversation has been compacted (the conversation is in its third stretch after
two compactions). The button is drawn without its frame, in small text, and is
one button rather than a text and a button so that its padding is the same on
both sides. A press opens a pane that shows the summary of the latest
compaction, the text that stands in the conversation in place of what the
compaction replaced, as Markdown. Before the first compaction, the button is
not shown.

The mod counts the summaries in the session's transcript file, the lines whose
JSON object has `isCompactSummary` set to `true`, when the session starts and
each time the mod loads. It reads the file with `jq` (`/usr/bin/jq` on macOS),
because a transcript is often larger than the 4 MiB that one `$.fs.read`
returns. A last line that is not yet complete JSON is one the engine is still
writing, and is not counted; any other line that is not JSON is an error. The mod also counts each summary the engine appends to the main
conversation as it compacts it, which it sees as the `user` row of a
`session.append` event whose `door` is `compaction`. A subagent's compactions
are not counted. Each summary is counted once, by its id, so a summary that
was appended but is not yet in the file is still counted when the mod loads
again. A `/clear`, a resume, or a fork carries on in another transcript without
a `session.start` event, so the mod counts that transcript's summaries afresh
when the `SessionStart` hook event says so. When the transcript cannot be read,
the error is shown in place of the button, and stays after later compactions,
as the count is then not known.

## Sorting sessions into sidebar sections

The mod also files the session in the desktop app's sidebar under the section
for its state: the first section, in sidebar order, that the sidebar shows and
whose name contains the state emoji of the session's title. A section can
therefore hold several states, such as one named `🧱 🚧`. Only whole emoji
count, so the state `❤` does not match a section named `❤️‍🔥`, and emoji are
compared without U+FE0F VARIATION SELECTOR-16, so `⏸` and `⏸️` match each
other. The state is the emoji the title starts with, or else the emoji that
follows the first `: `.

The session is sorted when the first turn of its own conversation after the mod
loads starts, and when a tool call that sets its own title or moves it to the
top level of the sidebar succeeds (`set_session_title` or `detach_session`
naming `self` or the session's own id). It is not sorted when the session
starts, because Claude Code reports that before it connects to the desktop
app's MCP servers. A call that names another session sorts nothing; that
session's own copy of the mod sorts it when it sets its own title. One sort
finishes before the next starts, so the last title set decides. The mod reads
the title and the session's section with `get_session`, the sections with
`list_sections`, and moves the session with `move_sessions`, all through the
desktop app's MCP servers. A session the desktop app did not start, such as one
in a terminal, has no `CLAUDE_CODE_HOST_SESSION_ID` and is never sorted.

The session stays where it is when no section's name contains its state, when
the title has no state, when the app has not named the session yet (as at the
first turn of a session started in the app), when it is pinned (moving a
pinned session unpins it), or when the app has not yet reported which section
the session is in. A session in a section whose name starts with `Arc:` also
stays; a session in any other section is moved out of it when its state
matches another section.
When a call fails, or the app answers in a form the mod does not expect, a
toast says why. According to the description of `move_sessions`, moving a
session switches the sidebar to a layout that shows custom sections if it was
not in one.

## Checking changes

From this folder:

    claude plugin validate .
    claude plugin test .

`claude plugin test` runs `tests/register.test.tsx`, which stands in for the
session title, the conversation, the pull request table, git, and the commands
a press runs, `tests/context.test.tsx`, which stands in for the engine's figures
for the context window, `tests/compactions.test.tsx`, which stands in for the
transcript file and the rows a compaction appends, and `tests/sort-session.test.ts`, which stands in for
the desktop app's session and sidebar tools.
Run both commands with the Claude Code that the desktop app runs, which is at
`~/Library/Application Support/Claude/claude-code/VERSION/*/claude.app/Contents/MacOS/claude`
for the newest VERSION there. The mod draws the spinner with the `Progress`
element, and the tests expect the band to be a list of one row per mod, both
of which an older `claude` on the `PATH` may lack.
To type-check, run `tsc -p .`. The `tsconfig.json` here extends
`.claude-plugin/types/tsconfig.json`, which a session that watches this folder
(`CLAUDE_CODE_PLUGIN_DIR_WATCH=1`) writes, with the API's declarations, each
time it loads the mod; git ignores that folder.
