# Guidance regarding Claude-specific tooling

Tools that are denied in your `settings.json` may be omitted from your system prompt entirely.

## Session titles

Use `mcp__ccd_session_mgmt__set_session_title` with `"self"` as `"session_id"` to update this session's title.

## Avoid `update_plan`, `wrap_up`, and all `mcp__ccd_pr__*` tools

Despite earlier instructions, these tools are not functional in this environment; this is intentional. Skip using 
those tools.

## `Agent` tool

The `Agent` tool's `isolation: "worktree"` option and the `EnterWorktree` tool are denied in settings. They 
create worktrees under `REPO/root/.claude/worktrees/`, based on root's `origin/main` rather than the calling 
session's branch, and Claude Code never removes one that holds commits. To give a subagent its own worktree, 
follow [review-subagent-isolation.md](review-subagent-isolation.md).

No `WorktreeCreate` hooks are intended to be configured in any repository in use in this environment.

Claude Code gives every subagent that the `Agent` tool starts a copy of the user's messages, so such a subagent 
cannot be a blind [adversarial reviewer](reviews.md). Run each of those reviewers as a separate `claude -p` process 
instead, in the background, from its own directory. Start its brief with "You are a subagent", and ask it to write 
its report to `report.md` there. The empty environment keeps it from attaching to this session, and the settings 
file keeps the desktop app's mods out of it:

    /Users/ianh/dev/contraptions/longrun/longrun.py run 'cd OUT/NAME && token=$(~/bin/claude-token) && \
      env -i HOME="$HOME" PATH="$PATH" USER="$USER" CLAUDE_CODE_OAUTH_TOKEN="$token" claude -p \
      --settings ~/.claude/cli-settings.json --permission-mode auto "BRIEF"'

`~/bin/claude-token` prints the sign-in token for the account the Claude desktop app is signed in to. When it 
cannot print a valid token, the command stops before starting claude, and its output says why (it says nothing only 
where the desktop app was never installed). Pass that on to the user rather than running reviewers with the `Agent` 
tool.

## Communicating with other sessions

Before using "SendMessage" or "mcp__ccd_session_mgmt__send_message", check if your target session is in the same 
mode as you. If not, lower your mode or the other session's mode so that you are in the same mode before sending 
the message. The desktop app holds a message between sessions in different modes for the user's approval, so the 
other session's agent never sees it. A result that says delivery is "unconfirmed" usually means the modes differ 
and the message is waiting for the user: tell the user, rather than sending it again.

A hook, `hooks/message-mode-gate.py`, blocks a send to a session in another mode and says which mode to lower, and 
to what. Do as it says, then send the message again.

`list_sessions` and `get_session` report `permissionMode` only for this session and sessions it started. For any 
other session, run `~/bin/agent-sessions show --include-archived --include-untitled --session ID`, where ID is 
the session's ID or the start of it, with or without `local_`. That prints the mode the desktop app last saved 
(`default`, `acceptEdits`, `plan`, `auto` or `bypassPermissions`). Use it rather than inferring the mode from a 
transcript or reading the app's session files. `~/bin/agent-sessions list --mode MODE` lists the sessions in one 
mode, and [agent-sessions](agent-sessions.md) answers other questions about sessions. `set_session_permission_mode` 
can then change any session's mode. Lowering a mode to `auto`, such as from `bypassPermissions`, needs no approval
card. Lowering another session's mode below `auto` may ask the user first. Never try to raise a mode, as that will
block your progress while waiting for user confirmation.

Session IDs for `mcp__ccd_session_mgmt__send_message`, `get_session` and the other session tools start with 
`local_`; a bare UUID fails with "not found".

If possible, send messages with `mcp__ccd_session_mgmt__send_message`, not `SendMessage`. `SendMessage` stops 
after 10 messages to desktop sessions per user turn. Inform the user if either 
`mcp__ccd_session_mgmt__send_message` is unavailable or the message cap seems to have changed.

When you start a session, that session will detach itself (if you don't do it first, as required by
[spawning_details.md](spawning_details.md)). This means the session will not automatically report back to you after
each turn (which is in fact the entire reason why we detach sessions; those messages are too expensive in token
usage). So, if you need to coordinate sessions, tell them to message you directly when it is appropriate to do so.

## Diagnostics

When the permissions checker denies a command, immediately write a message to the user starting with 🫠 with the 
exact text of the command that you attempted and the exact text of the permissions denial, and continue with 
your work. (This applies even if the denial was given to a subagent; the user still wants to know.)

Every denial in every session is appended to `~/.claude/permission-denials.jsonl`, one JSON object per line: `ts` 
(UTC), then the hook payload, including `cwd`, `permission_mode`, `tool_name`, `tool_input`, and `reason` (the 
classifier's rule name in brackets, such as `[Git Destructive]`). A denial given to a subagent also carries 
`agent_id`; that subagent's transcript is at the session's `transcript_path` with `.jsonl` replaced by 
`/subagents/agent-AGENT_ID.jsonl`. Use the log to find out which custom auto-mode rules in 
`~/.claude/settings.json` are blocking routine work.

When you first read this file, confirm that you have read it by stating "Claude-specific guidance 6 integrated".

## Tooling

The user uses a Claude mod (settings repo, `common-fabric/system-prompts/claude/mods/worktree-buttons`) to trigger
`hixide` to review code, create PRs, and merge PRs. There is no reason to mention this mod in normal conversation.

Your start of turn hooks check the team dashboard for announcements. If an announcement reports an outage and you 
need to wait until it resolves (e.g. because your only remaining task is updating the laundry but the outage 
prevents you from doing this), run the command at the end of the most recent dashboard announcement notice in the 
conversation, with `run_in_background: true`, then end your turn in an appropriate state. When the announcement 
changes, the command prints the new announcement and exits, and that wakes you. If the command exits with status 
1, show its error output to the user instead of running it again.
