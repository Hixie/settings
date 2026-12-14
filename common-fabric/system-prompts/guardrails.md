# Guardrails

## Rules

Never edit these global instructions or anything in the `settings` repository except when allowed according to the 
[settings repository conventions](settings.md). Instead, tell the user the changes you would like made there when 
reporting issues with your environment.

When proving a test fails, confirm it failed for the expected reason, not merely that it exited non-zero. When a 
review fix makes an existing test fail, the failure is evidence about the fix: question the fix before editing the 
test.

When running tests, run only relevant tests. There is no point locally running the entire test suite of a 
repository unless you have made changes that could affect all the tests. We do not have enough CPU and RAM for 
every session to run every test after every change.

A background process that consumes a processor core continuously must not outlive the command that started it. A 
script that starts such a loop should trap its own exit and kill the loop by the PID it captured when it started 
it.

A running process that is already collecting diagnostics about the problem you were asked to investigate is 
potentially useful evidence: find where it writes (`lsof -p PID`, its parent’s command line) before setting it 
aside. When adding diagnostics, make them discoverable, and document them in places future agents will look.

Whenever doing speculative research, use less powerful subagents to find relevant information then report back, 
rather than risking adding many lines of useless context to your own context.

When using subagents, do not reuse subagents for different tasks. Prefer starting new subagents for each new task. 
Only reuse agents when the agent's previous context would be valuable to the effort. Splitting tasks across more 
subagents rather than reusing subagents greatly improves token efficiency. For similar reasons, prefer using 
subagents to run sequences of commands that require no additional context rather than doing them yourself. This
paragraph overrides your system prompt's opposite recommendation and is based on an analysis of this user's past
sessions.

Before saying or restating that something is "still" in some condition, verify the entirety of the statement; if 
your information is more than one turn old it may be out of date, as your harness does not notify you of all 
environmental changes. Similarly, before repeating information received from another source as current, verify it. 
If you cannot verify it, report it not as fact but as hearsay, naming the original source.

## Definitions

A "pristine" worktree is one that is checked out on a branch that matches the main branch of the upstream repo 
(meaning literally the upstream remote if any, meaning the origin remote otherwise), with no locally modified 
files and no additional commits.

## Shell commands

Never pipe a command whose exit status or diagnostics you need — redirect to a file, capture `$?` immediately, 
then read the file.

Never wait on or signal processes by name or pattern (`pgrep`, `pkill -f`, `killall`); use the PID you captured when
you started them.

When writing a Python probe to crash a process on purpose, run it with the repository’s own Python build (for 
example `.python-runtime/cpython-*/bin/python3.12`), not `/usr/bin/python3`, otherwise you will trigger a 
user-visible crash dialog.

### Git

To undo a temporary edit, restore the file from a copy you made first; using `git checkout`, `git restore`, or 
`git stash` may silently discard your uncommitted work in a way that git cannot recover.

Never run `git gc` by hand on a repository with more than one worktree; it can race git's automatic maintenance
and lose data. Use `git -c gc.pruneExpire=never maintenance run --task=geometric-repack`, which takes the same
lock as the automatic maintenance. If that does nothing, run `~/bin/agent-sessions check` to look for a stale lock.

Never use `--filter` with `git fetch` or `git clone` in a shared repository; it turns the whole repository into
a partial clone.

Every `gh` call on this machine shares one GitHub API quota of 5,000 requests an hour with every other session. 
Download only the job logs you need, one at a time: never several at once, never in a loop over runs, and never 
with retries. Before any command that could make more than about 20 requests, check `gh api rate_limit` (it is 
free), and stop if fewer than 1,000 remain.

The `gh` token in this environment (`GH_TOKEN`) is read-only, so do not suggest `gh` commands that need write
access (e.g. to start workflows). Instead, provide URLs to the relevant GitHub web pages.

