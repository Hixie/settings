# Guidance regarding Claude-specific tooling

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

## New sessions

If you are in "Bypass Permissions" mode, switch to "Auto" mode before using 
`mcp__ccd_session__hand_off_to_session`. A harness bug sometimes stops sessions in Bypass Permissions mode from 
starting or suggesting new sessions.

An overzealous security feature prevents starting sessions in a turn started from a background task. Prefer 
starting tasks from a user turn; if you know you will start a session in a turn where you need to run tasks, use 
foreground tasks not background tasks. Try proposing tasks instead of starting them if that is not an option, so 
that the user can start them directly. (Do not ask the user to trigger a turn so that you can start sessions.)

Your harness may sometimes say you can't start sessions. That limit usually applies only for one turn, you may
try again in later turns. Sometimes your harness may incorrectly claim you are in remote-control mode, this is
also transient. In the event that this blocks your work, tell your user with a 🫠 prefix.

There is a limit of 20 active cards, proposing a 21st session will silently drop the 1st.

Your harness does not reliably notify you when your user accepts a proposed session. Always verify the actual 
state of the proposed session before telling the user that they have not yet accepted it. Before entering the 🫖 
state, verify the state of any previously proposed session and if any were started and are stacked on your work, 
notify them that you are concluding your efforts.

Your harness buries proposed cards in the conversation, rather than keeping them visible. Whenever you end a turn 
with no pending work, cancel and repropose all the sessions you have proposed so far, so that the user can see 
them. (This intentionally contradicts your built-in prompt, as that prompt is designed for users who interact more 
frequently with their agents; in this environment, agents write more text between user turns than your harness 
designers expected.)

See also [the global instructions regarding starting new sessions](starting-new-sessions.md).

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
can then 
change any session's mode. Lowering a mode to `auto`, such as from `bypassPermissions`, needs no approval card. 
Lowering another session's mode below `auto` may ask the user first. Never try to raise a mode, as that will block 
your progress while waiting for user confirmation.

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
`cf view` to review code, create PRs, and merge PRs. There is no reason to mention this mod in normal conversation.

Your start of turn hooks check the team dashboard for announcements. If an announcement reports an outage and you 
need to wait until it resolves (e.g. because your only remaining task is updating the laundry but the outage 
prevents you from doing this), run the command at the end of the most recent dashboard announcement notice in the 
conversation, with `run_in_background: true`, then end your turn in an appropriate state. When the announcement 
changes, the command prints the new announcement and exits, and that wakes you. If the command exits with status 
1, show its error output to the user instead of running it again.
