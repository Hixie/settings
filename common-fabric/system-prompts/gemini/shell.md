# Guidance for Antigravity when using the shell

## Read files with `read_file`

Prefer `read_file` (up to 800 lines or 46 KB per call, paged with `StartLine` and `EndLine`) over `cat`, `head`, 
or `sed`. Use `run_command` for searches (`rg`, `grep`) and running commands, not for printing file contents.

When writing briefs for [review subagents](reviews.md), give them the exact path to the patch they should read and 
name `read_file` explicitly as the tool to use.

## Working directories

Each `run_command` runs in a fresh shell session. A `cd` does not persist to the next call. Pass explicit paths or 
`git -C PATH` rather than relying on an earlier `cd`.

## Background tasks and stopping processes

Any `run_command` that runs past `WaitMsBeforeAsync` continues in the background as a task and wakes you when it 
finishes. Use `WaitMsBeforeAsync: 500` (with `IsDaemon: false`) for commands intended to run in the background, and 
do not poll them or set timers to check on them.

To stop a process you started, use `manage_task` (`kill`) for a background task or `longrun.py stop RUN` for a 
longrun run.

To stop another process belonging to this conversation, such as an orphan or one whose handle you lost to a
context summary, run:

    /Users/ianh/dev/contraptions/stop-own/stop-own.py [--tree] [--signal NAME] PID ...

It signals a PID only when the process carries your `ANTIGRAVITY_CONVERSATION_ID` in its environment, runs in the
same `~/dev/commonfabric/REPO/XX` worktree as the command's current working directory (`REPO/root` and
`~/dev/commonfabric` never match), or names your scratchpad in its working directory or command line. `--tree`
also stops each descendant that meets one of those conditions itself. It refuses every other PID, printing the
process's working directory and command line, and exits with status 1. Run it with the environment Antigravity
gives you: do not set `ANTIGRAVITY_CONVERSATION_ID`, `CLAUDE_PID`, `CLAUDE_CODE_SESSION_ID`, or `HOME` for it. If
stop-own refuses a process that you believe is yours, report its PID, working directory, and command line to the
user rather than running bare `kill` on a PID found with `ps`, `lsof`, or `pgrep`.

## Terminal sandbox and one outward action per command

When Antigravity's terminal sandbox is disabled (for example in Turbo mode), `BypassSandbox` is omitted from
`run_command`'s tool schema and passing it causes a validation error; omit `BypassSandbox` whenever it is not in
`run_command`'s parameters. When `BypassSandbox` is present, try commands inside the sandbox first (`BypassSandbox:
false`) and run a command that changes something outside your worktree and scratchpad — or that needs network
access or paths outside the workspace — in its own `run_command` call with `BypassSandbox: true` only when the
sandbox blocks it. Do not chain an unsandboxed step with read-only preparation steps using `&&` or `;`; split them
so only the single command that needs it runs outside the sandbox.

## Long commands

Run any command that can take more than a couple of minutes, such as a test suite, a build, a gate, or a job that 
waits in a queue, through `longrun`:

    /Users/ianh/dev/contraptions/longrun/longrun.py run 'COMMAND'

`run_command` has no short timeout cap once a command moves to the background, so no timeout flag is needed. Let 
the background task wake you when `longrun` exits; do not poll, sleep, or read the log while it runs.

When the command ends, `longrun` prints its exit status, how long it took, the log's path, and the relevant summary 
lines. Read the log by line number only for what that summary leaves out.

If the command prints nothing but hang warnings for 10 minutes, `longrun` exits with status 75 and a `STALLED` 
report. Decide immediately whether to wait (`.../longrun.py wait RUN`) or stop (`.../longrun.py stop RUN`). If 
you wait for a stall for more than an hour, report precisely what is happening to the user.

If the computer switches to battery power during a run, `longrun` exits with status 75 and an `ON BATTERY` report. 
If the run is not worth battery power, set your state to 🔋 and run `.../longrun.py wait --freeze-on-battery RUN` 
(or pass `--freeze-on-battery` to `longrun.py run` from the start). Otherwise run `.../longrun.py wait RUN` or 
`.../longrun.py stop RUN`.

Pass `--keep` only when the command's job is to start a process that should outlive it (such as a dev server). Give 
`longrun` the bare command and run `longrun` itself bare: do not pipe through `tail` or `grep`, redirect its 
output, or wrap it in `$(...)`.

## The shell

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
