# Guidance for Claude when using the shell

## Read files with `Read`

Rather than `cat`, `head`, or `sed`, prefer reading with the `Read` tool, paging with `offset` and `limit` (up to 
2,000 lines a page). Use `Bash` to search (`grep`, `rg`) and to run commands, not to print file contents. This 
overrides earlier instructions saying that you can do much of your work through the Bash tool when it is the 
simpler route: using Bash rather than Read ends up being the more complicated route in practice. Bash output over 
30,000 characters is saved to a file with only a preview shown, which costs an extra call, and Read will notify you 
when files change, unlike Bash.

When writing briefs for [review subagents](reviews.md), tell them the precise path to the patch you want them to 
read, and name the `Read` tool explicitly as the mechanism they should use to read it.

## Long commands

Run any command that can take more than a couple of minutes, such as a test suite, a build, a gate or a job that 
waits in a queue, through longrun, in one call:

    /Users/ianh/dev/contraptions/longrun/longrun.py run 'COMMAND'

Set `timeout: 2147483647`, the longest timeout Claude Code allows, on that Bash call and on every 
`.../longrun.py wait` and `.../longrun.py stop` call, unless it sets `run_in_background`. The call then blocks until 
the command ends. Do not poll, sleep or read the log while it runs.

A hook adds that timeout to a longrun call that lacks it. When a hook changes a call, auto mode refuses later calls 
in the same response that are not read-only, with a message that it "gave no verdict".

When the command ends, longrun prints its exit status, how long it took, the log's path, and the part of the log 
that matters, numbered as in the log: the test runner's summary when longrun recognises it, and otherwise the last 
lines. Read the log only for what that part leaves out, by line number.

If the command prints nothing but hang warnings for 10 minutes, the call returns with exit status 75 and a
report that starts with `STALLED`. The command is still running. The report says what each of its processes is
doing. Decide at once what to do:

- If a process is waiting for something that will come, such as a free slot in a queue, or is busy in a long 
  silent step, run `.../longrun.py wait RUN`. It blocks until the command ends or stalls again. If the command 
  prints something other than hang warnings, it stalls again after another 10 minutes of silence. If it prints 
  nothing else, the next report comes after twice as long as the last, counted from when `wait` starts: 20 
  minutes, then 40, then 80. Each report says how long the next `wait` will be if the command stays silent.

- If a process is waiting for something that will never happen, run `.../longrun.py stop RUN`, then fix the cause.

A report that follows a `wait` with no output in between means the step you expected to finish has not finished. 
Wait again only if you can name what the command is waiting for and why it has not arrived yet. Otherwise, stop 
it. Each report is kept as `stall-N.txt` in the run directory, so you can compare it with the earlier ones.

A script you write for yourself should print a line as each step starts or finishes, even when its results go to 
files. Print only real progress, never on a timer. Give `--quiet MINUTES` only for a command that cannot print 
progress and is known to stay silent for more than 10 minutes, set to about how long it stays silent. The 
intervals then start at that many minutes instead of 10, and double in the same way.

If you are ever waiting for a longrun STALL for more than an hour, report precisely what is happening to the user.

If the computer switches to battery power while a run is going, the call returns with exit status 75 and a report 
that starts with `ON BATTERY`. The command is still running. Decide at once whether the run is worth the battery. 
If it is not, set your state to 🔋 and run `.../longrun.py wait --freeze-on-battery RUN`: it freezes the command's 
processes until the computer is back on wall power, then lets them continue, and blocks until the command ends or 
stalls. Otherwise run `.../longrun.py wait RUN` to let it run on battery, or `.../longrun.py stop RUN` to end it. A 
freeze can make a test whose timeout counts real time fail once it continues; if the run fails that way, run it 
again rather than treating it as a real failure. To have a long command frozen whenever the computer is on battery 
from the start, give `--freeze-on-battery` to `.../longrun.py run`, and set your state to 🔋 in the same way. When 
the work that battery power holds up is one long command, run it this way rather than ending your turn in 🪫: the 
run continues by itself when wall power returns, while a session in 🪫 continues only when a message reaches it.

When the command's job is to start a process that outlives it, such as `bench-weaver.sh up`, a development server 
or a local service, give `--keep`:

    /Users/ianh/dev/contraptions/longrun/longrun.py run --keep 'COMMAND'

Without it, longrun ends whatever the command leaves running when it exits, and the result lists what it ended. Do 
not give `--keep` to a test suite or a build to make that list go away: a test or build that leaves processes 
running has a bug to fix.

In a main session, use `run_in_background: true` on a `.../longrun.py run` only when you have other work to do 
while the command runs. If you would end your turn right after launching it, block instead. If you do run `longrun` 
in the background, you will be notified when it ends or stalls, and its output is the same short report.

In a subagent, always block. Claude Code moves a subagent's call to the background after a few minutes, whatever 
its timeout, unless the call starts with `sleep`, so the hook starts a subagent's longrun call with `sleep 0;`, 
and also adds the subagent's ID to it. Because the hook changes the call whatever its timeout, make a longrun call 
the last call in its response. Do not end your turn, read the log, or sleep while a run is going.

### No pipes with longrun

Give longrun the bare command, and run each longrun call, `run` and `wait` alike, bare too. Do not pipe either 
through `tail` or `grep`, do not redirect their output, and do not wrap a longrun call in `$(...)`. longrun keeps 
the command's whole output in a log, and a command whose output goes to `tail` prints nothing until it ends, so it 
looks stalled. longrun's exit status is the result: the command's own status, or 75 for a 
stall or a switch to battery. A pipeline reports `tail`'s status instead. longrun's report is already short, and 
it opens with how the command ended, which is the part `tail` would drop.

## Stopping processes

To stop a process you started, use `TaskStop` for a background task and `.../longrun.py stop RUN` for a longrun 
run. The permission classifier allows both.

To stop any other process of yours, such as one whose handle you lost to a context summary and found again with 
`ps`, `lsof`, or `pgrep`, run:

    /Users/ianh/dev/contraptions/stop-own/stop-own.py [--tree] [--signal NAME] PID ...

It signals a PID only when the process descends from your Claude process, runs in your own 
`~/dev/commonfabric/REPO/XX` worktree, or names your scratchpad as its working directory or on its command line. 
It refuses every other PID, printing the process's working directory and command line, and then exits with status 
1. `--tree` also stops each descendant that meets one of those conditions itself.

A permission rule allows stop-own without consulting the classifier, but only when it is the whole command. Find 
the PID in an earlier call, and do not put a `cd` before it, pipe into it, use `$(...)` in its arguments, or set a 
variable in front of it. Run it with the environment Claude Code gives you: do not set `CLAUDE_PID`, 
`CLAUDE_CODE_SESSION_ID`, `ANTIGRAVITY_CONVERSATION_ID`, or `HOME` for it, and do not change directory into 
another session's worktree to run it.

Do not run `kill` on a PID you found with `ps`, `lsof`, or `pgrep`. The permission classifier sees your command 
but not the output of your earlier commands, so it cannot tell that the process is yours, and it denies the 
command. If stop-own refuses a process that you believe is yours, report its PID, working directory, and command 
line to the user rather than working around the refusal.

## One outward action per command

Run a command that changes something outside your worktree and scratchpad in a Bash call of its own. Examples are a 
push, a process signal, a worktree removal, a deploy, and a topics board write. Do not prefix it with `cd`, chain 
it with `&&` or `;`, pipe it, or bundle reads with it. Run the checks it depends on in an earlier call.

The permission classifier judges a whole command at once, so a denial of one step loses every other step in that 
command. A permission allow rule applies only when every part of a compound command matches it.

## The shell

Commands run in zsh, not bash. `~/.zshenv` sets options in the shell that runs each agent command so that it 
expands words the way bash does:

- a glob that matches nothing, or a malformed glob, is passed on as typed;
- a word starting with `=` is an ordinary word, so `echo ===` and `[ a == b ]` work;
- an unquoted `$var` is split on whitespace and globbed;
- arrays start at 0, and neither `"$v[0]"` nor `$ref:src/x` is a subscript or a modifier;
- `[[ =~ ]]` fills `BASH_REMATCH`;
- `echo` does not interpret backslashes unless given `-e`.

`~/.zshenv` also disables zsh's `log` login-watch builtin in that shell so `log` runs `/usr/bin/log`.

A zsh script that a command runs keeps zsh's defaults.

No option changes the following, so avoid these bash idioms:

- `status` is a read-only variable. Name an exit code something else, such as `rc`.
- `path` is the array form of `PATH`. A variable named `path` replaces the command search path.
- `PIPESTATUS` does not exist. The zsh equivalent is `pipestatus`, which also starts at 0 in agent shells.
- `shopt`, `mapfile`, and `readarray` do not exist. `read -a` is spelled `read -A`.
- `${x,,}`, `${x^^}`, `${!x}`, and `${!arr[@]}` are bad substitutions.
- `VAR=x time cmd` is a parse error. Write `time VAR=x cmd`.

`/bin/bash` is version 3.2, which also lacks `mapfile`, `${x,,}`, and associative arrays.

## `grep`

In Claude Code shells, `grep` is a function that runs the bundled ugrep with `-I` and `--ignore-files`. It 
silently skips any file that looks binary, even a file named on the command line. In that case there is no output, 
even with `-c`, and the exit status is 1. A recursive search also skips every file that a `.gitignore` excludes. 
Test and probe logs often contain control bytes or broken UTF-8, and they are often in ignored directories. For 
those, use `command grep`, the system grep, which searches everything and prints "Binary file ... matches". With 
the function, `-a` stops it skipping binary files and `--no-ignore-files` stops it skipping ignored ones.

## Working directories

A `cd` inside a command changes the session's primary working directory for the rest of the current turn when the 
target lies inside the directory tree the session is already allowed to work in; this change is not carried past 
the turn boundary. Using `run_in_background: true` will avoid changing the directory in your session.

The directory changing back happens silently at a turn boundary. Generally, an unexplained working-directory 
change in the environment block (reported after the next command) is caused by the turn-boundary revert, not 
something you did.

A `cd` to a directory outside the tree the session is allowed to work in will report "Shell cwd was reset to" with 
no environment update at all (though the command itself still runs in the target directory).

The `change_directory` tool moves the session durably but always requires user confirmation; this will seem to you 
like an instantaneous action but in reality will stall your session because the user may not see it for many 
hours. You will not experience this stall, but the user will: the median cost is 4m39s, one call in twelve exceeds 
an hour, the worst on record took three days. A seemingly fast return is not evidence that no confirmation was 
required. Prefer not using it at all. If you must, use it only once, at the start of the session, and only if your 
task is not time-sensitive.

The cheap (no confirmation, so no interruption) alternative to `change_directory` within the session's current 
working directory is a `cd` at the start of each turn.

When `change_directory` moves the primary directory, the previous one is dropped from the allowed list. This means 
that toggling back and forth requires multiple user confirmations.

The `change_directory` tool takes effect at the end of a turn; subagents spawned during that turn will _not_ be 
affected by it (they will see the old directory).

## Versioning

When you first read this file, tell the user: Read 🐚 19.
