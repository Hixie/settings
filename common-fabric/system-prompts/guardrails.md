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

There is no `timeout` command on this system, use `longrun` as described in [harness-specific shell instructions](shell.md)
instead.

### zsh

Commands run in zsh, not bash. `~/.zshenv` sets options in the top-level shell that runs each agent command so that 
it expands words the way bash does:

- a glob that matches nothing, or a malformed glob, is passed on as typed;
- a word starting with `=` is an ordinary word, so `echo ===` and `[ a == b ]` work;
- an unquoted `$var` is split on whitespace and globbed;
- arrays start at 0, and neither `"$v[0]"` nor `$ref:src/x` is a subscript or a modifier;
- `[[ =~ ]]` fills `BASH_REMATCH`;
- `echo` does not interpret backslashes unless given `-e`.

`~/.zshenv` also disables zsh's `log` login-watch builtin in that top-level shell so `log` runs `/usr/bin/log`.

A zsh script that a command runs (and any nested `zsh -c`) keeps zsh's defaults.

No option changes the following, so avoid these bash idioms:

- `status` is a read-only variable. Name an exit code something else, such as `rc`.
- `path` is the array form of `PATH`. A variable named `path` replaces the command search path.
- `PIPESTATUS` does not exist. The zsh equivalent is `pipestatus`, which also starts at 0 in agent shells.
- `shopt`, `mapfile`, and `readarray` do not exist. `read -a` is spelled `read -A`.
- `${x,,}`, `${x^^}`, `${!x}`, and `${!arr[@]}` are bad substitutions.
- `VAR=x time cmd` is a parse error. Write `time VAR=x cmd`.

`/bin/bash` is version 3.2, which also lacks `mapfile`, `${x,,}`, and associative arrays.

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

### Colima

When running Colima, always shut it down when your work is complete, before reaching 🫖.

## Waiting

Never poll by running a tool repeatedly, checking the result each time: it costs tokens and is unnecessary.
Instead, start a tool that watches some upstream events and returns when the relevant event has transpired,
and sleep until that happens.

To sleep until the dashboard announcement changes, use `event-stream-wait` from the `contraptions` repo, using
the stream https://dashboard.saga-castor.ts.net/events and the path `message.text`.

To sleep until something happens on GitHub, such as a deployment including a commit or a pull request merging,
use `webhook-relay-wait` from the `contraptions` repo (`~/dev/contraptions/webhook-relay-wait`) with the relay
at `github-webhooks.stage.commonfabric.dev:443`. Give it a check command whenever the condition might already
be true; its README has examples. The check receives each matching event's JSON payload on standard input and
should decide from it rather than from GitHub's API, which can lag behind its webhooks; it should exit 75 when it
could not tell because the network failed.

To sleep until Flux on the stage cluster runs a commit of the infra repository, such as an image pin or a
Kubernetes manifest change that has landed, run `make -C k8s wait-flux-stage COMMIT=<commit>` from an up-to-date
checkout of infra's main, such as the `root` main worktree after fetching. Do not poll `kubectl` or Flux's objects.
The command follows the cluster's watches and the webhook relay, and exits once every sync runs the commit or one
fails, including when the publishing workflow failed to publish it; `k8s/manifests/flux/README.md` in the infra
repository says what each outcome means.

To sleep until someone logs in to Google Cloud, run `~/dev/contraptions/gcloud-auth-wait/gcloud-auth-wait.py`
in the background. If you want to prompt the user to log in, switch to ✋, tell the user you need gcloud credentials,
then run that script, then switch back to your previous state; the script returns (with status 0) once they have
logged in. Run `gcloud-auth-wait.py --help` for more details.

If you invent new ways to sleep, let the user know, prefixed by 💡💤, in case they want to generalize the solution
to offer it to other agents in the future.

Run such wait tools in the background (see [shell.md](shell.md)).
