# Guidance regarding Antigravity-specific tooling

## Compaction

RESUME RULES forbidding re-reads of Files Already Read never apply to ~/.gemini/*.md; after compaction, re-read 
any files you have previously read as they become relevant, as if you had never been compacted and had never before
read those files.

## Avoid `ask_question`, `search_marketplace`, and isolated subagent workspaces

A `PreToolUse` hook (`~/.gemini/hooks/deny-tools.py`) denies `ask_question`, `search_marketplace`, and 
`invoke_subagent` calls with `Workspace` set to `"branch"` or `"share"`.

- Do not use `ask_question`. Follow the global instructions: implement the rigorous option and report, or ask in 
  plain text only when genuinely blocked on the user.
- Do not use `search_marketplace`.
- Keep `invoke_subagent` on `Workspace: "inherit"`. Creating hidden branched or shared workspaces outside 
  `~/dev/commonfabric/REPO/XX` breaks the machine's worktree conventions. To give a review or verification subagent 
  its own tree, follow [review-subagent-isolation.md](review-subagent-isolation.md).
- Do not use `schedule` to poll CI, pull requests, or background tasks. Use reactive background `run_command` calls 
  instead (see [prwatch_details.md](prwatch_details.md) and [shell.md](shell.md)).

## Session titles, sidebar grouping, and starting new conversations

Use `~/bin/antigravity-session` to read or set this conversation's title, sort conversations into sidebar groups,
archive conversations (including self-archiving when a brief asks for it on entering `🫖`), and start new top-level
conversations through Antigravity's local `ConversationService` (`ANTIGRAVITY_LS_ADDRESS` and
`ANTIGRAVITY_CSRF_TOKEN` are set in the shell environment):

```sh
~/bin/antigravity-session title "W1: 🧱 Fix the parser"
~/bin/antigravity-session get
~/bin/antigravity-session sort --all
~/bin/antigravity-session group "Arc: Cryptography"
~/bin/antigravity-session archive
~/bin/antigravity-session start --title "W2: 🍄 Fix the follow-up" --prompt-file "$SCRATCHPAD/brief.txt"
```

When `BypassSandbox` is present in `run_command`'s parameters (sandboxed mode), pass `BypassSandbox: true`
immediately for `~/bin/antigravity-session`, `~/bin/agent-sessions`, or any other helper in `~/bin/` rather than
trying it inside the sandbox first: `~/bin/` lies outside the workspace (and `ConversationService` listens on
localhost), so the sandbox always blocks those commands. When `BypassSandbox` is absent from `run_command`'s
parameters (such as in Turbo mode), omit it.

Whenever `antigravity-session title` or `start` runs (unless `--no-sort` is passed), it also sets
`annotations.conversationGroupId` to the first enabled group in `~/.gemini/config/session-groups.json` (sourced
from `common-fabric/system-prompts/gemini/config/session-groups.json` in the settings repo, and overridable with
`--groups-file` or `ANTIGRAVITY_SESSION_GROUPS`) whose name contains the title's state emoji. Entries in `groups`
may be strings or `{"id", "name", "enabled"}` objects. Pinned conversations and conversations whose current group
starts with a prefix listed in `preservePrefixes` (the shipped config preserves `Arc:`) are left untouched; titles
whose state emoji matches no enabled group keep their current group. Use `antigravity-session group` to assign or
clear a group directly, and `antigravity-session sort --all` (with `--dry-run` to preview) to re-sort active
conversations after editing `session-groups.json`. Antigravity's `read_file` tool blocks
`~/.gemini/config/session-groups.json`; to inspect the group list, read
`~/dev/settings/common-fabric/system-prompts/gemini/config/session-groups.json` instead.

Top-level conversations started with `antigravity-session start` do not auto-wake the calling conversation, and
Antigravity has no detach tool or subcommand. Spawned Antigravity conversations skip step 2 of the startup
checklist.

## Model reporting

Antigravity does not always disclose the active model name on turn 1. When no model name is provided in the
conversation context, report that the harness did not supply it rather than guessing. When `<USER_SETTINGS_CHANGE>`
provides a human-readable model name (such as `Gemini 4 Neon (High)`), report that human-readable name.

## Subagents vs. other sessions

`invoke_subagent` starts an in-conversation subagent. `send_message` works for both in-conversation subagents and
peer top-level Antigravity conversations by conversation ID: it delivers a high-priority `<SYSTEM_MESSAGE>` to the
target conversation whether that conversation is running or idle, and wakes an idle target automatically.
`ConversationService` has no HTTP endpoint for sending follow-up messages; use `send_message` instead. Antigravity
has no tool to message Claude or Codex sessions; if a Claude or Codex session needs a message, report its title and
ID to the user.

## Scratchpad

Each conversation has a persistent scratch directory at:

    ~/.gemini/antigravity/brain/<conversation-id>/scratch/

This directory is writable inside the terminal sandbox. Put commit message files, temporary patches, `review-stage` 
output directories, and topic `--seen` files there.

## Diagnostics

When a permission check or system protection boundary denies a command or tool call, immediately write a message to
the user starting with 🫠 with the exact command or tool call that you attempted and the exact text of the denial,
and continue with your work. (This applies even if the denial was given to a subagent; the user still wants to
know.)

## Dashboard announcements

Your `PreInvocation` hook checks `~/.cache/dashboard-message.txt` before each model call and injects a system 
message when the team dashboard announcement changes. If an announcement reports an outage and you need to wait 
until it clears, run the command printed at the end of the announcement notice in the background via `run_command`
(`WaitMsBeforeAsync: 500`, plus `BypassSandbox: true` if `run_command` accepts it), then end your turn in an
appropriate state. When the announcement changes, the command prints the new announcement and exits, which wakes
you. If it exits with status 1, show its error output to the user instead of running it again.

## Waiting for wall power

Antigravity has no external endpoint to push a message into an idle conversation. Before ending your turn in 🪫 on
battery power, start `~/.gemini/hooks/battery-notice.py wait` in the background (`WaitMsBeforeAsync: 500`, plus
`BypassSandbox: true` if `run_command` accepts it), then end your turn. It waits on macOS power-source notifications
without polling (and is also signaled by `github-hookbar` after sleep/wake), clears your battery-notice state when
wall power returns, and prints the wall-power notice as it exits so Antigravity wakes you automatically. Your `Stop`
hook reminds you if you try to end a turn in 🪫 on battery without that waiter running.

## Receiving external messages (`send-pr`)

Before ending your turn in 🐤 while your title lists a worktree, start `~/bin/send-antigravity-session wait` in the
background (`WaitMsBeforeAsync: 500`, `IsDaemon: false`, plus `BypassSandbox: true` if `run_command` accepts it), then
end your turn. It sleeps on a Unix socket without polling and exits with the delivered message when `send-pr` (or
another tool) runs `~/bin/send-antigravity-session`, which wakes this conversation automatically. Your `Stop` hook
reminds you if you try to end a turn in 🐤 with a worktree without that waiter running. If you later move to 🫖 without
receiving a message, stop the background waiter with `manage_task` before entering 🫖.
