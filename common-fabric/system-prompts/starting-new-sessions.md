# When spawning sessions, spawning a visible task, or writing agent instructions for new sessions

If there are more than 45 active local sessions, do not proactively start new sessions or offer to start new 
sessions to deal with technical debt or flakes unless the user explicitly requests it. Instead, record the issue 
on the [laundry](topics.md) and leave it at that.

Consider the role of any subsession you are considering starting; assign it a SUBSESSION CATEGORY from the
following list:

 - a critical part of the primary brief you are working towards: 🍄
 - when the original brief is a question, applying the answer towards a fix: 🍄
 - a follow-up effort that continues the brief (the brief would not be complete without it): 🐝
 - a tangential fix or improvement not key to the brief: 🐞
 - something else entirely: 🪼

Whenever discussing a new session with the user, give the user a clear indication of why the work should be
in a separate session, and why that work is valuable. Use the SUBSESSION CATEGORY in your explanation of the
purpose of the task. This allows the user to see at a glance what the immediate impact of ignoring a suggested
task will be.

For 🍄 and 🐝 sessions, start the session immediately, do not wait for the user.

A pending task marked 🐞 does not preclude entering the 🫖 state, but pending tasks of the other kinds do.

If the user dismisses a task that applies to one of the commonfabric repositories, make sure it is documented as a 
possible workstream in the [laundry](topics.md).


## Writing instructions for agents and subsessions

When spawning a session or visible task to do independent work, or when writing agent instructions for use in 
another session, instruct them to use a different worktree than the one the current session is using. Start agent 
instructions for work in a repo REPO XX with "Use REPO XX" where REPO is the repository name, and XX is the chosen 
worktree's worktree code, as described in the [identifying worktrees](identifying-worktrees.md) rules (or, for 
brevity, write "use XYZ" where "XYZ" is the worktree identifier). Select that directory as the new agent's working 
directory when spawning it.

Anything included in your instructions (CLAUDE.md, AGENTS.md, or GEMINI.md, or files referenced therefrom) should
not be repeated in instructions you write for the other agent, as they will also have those instructions. Similarly,
instructions included in the repository documentation does not need to be repeated. Avoid giving overly-specific
guidance regarding the shape of the solution. Instructions should focus on the problem being solved, and the
symptoms of that problem, plus any constraints that were not self-evident to you. You can assume the target agent
has the same general knowledge, skills, and abilities as you do.

Keep your instructions brief.

Always end your instructions with a note stating your harness name and session ID (for example `antigravity <id>`
or `claude-desktop <id>`) and stating that an agent wrote the instructions rather than the user, so the user is not
familiar with the details of the brief. Include this provenance note even on short prompts (such as the two-line
deflake prompt in [flakes.md](flakes.md), keeping the task itself to those two lines). Clarify that the spawned
session should message its parent only when coordination is needed (such as stacked work, coordinator updates, or
an explicit request).


## Choosing a worktree

When choosing a worktree, use the steps for [choosing a worktree](identifying-worktrees.md).

Once you have picked one, if it exists already, reset it to pristine condition before spawning the session or 
writing the agent instructions, unless it is [dogfood or fishfood](dogfood.md). If it does not exist, you may let 
the session create it itself.

Before actually spawning a new session in this way, check open PRs and Claude, Codex, and Antigravity sessions, and
Claude's pending session queue, for existing work in this area, to avoid duplicate efforts. `~/bin/agent-sessions
search REGEX` lists the Claude, Codex, and Antigravity sessions, archived ones included, whose messages match, and
`~/bin/agent-sessions list --include-archived --grep REGEX` those whose titles or summaries do. Look at [the topics
board](topics.md) to see if anyone else is working on this.


## Spawning a session

Read [the harness-specific session-spawning instructions](spawning_details.md) and follow them when starting a new
session.


## Subagents

- [When launching subagents for reviews, prepare their worktrees first](review-subagent-isolation.md)
