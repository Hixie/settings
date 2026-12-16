# Antigravity-specific session-spawning instructions

When spawning a new user-visible conversation, run `~/bin/antigravity-session start --title "WORKTREES: CATEGORY
SUMMARY" --prompt-file FILE` (with `BypassSandbox: true` immediately if `run_command` accepts it; omit
`BypassSandbox` when absent, such as in Turbo mode). Pass `--model MODEL` when a specific model is needed; otherwise
`CreateConversation` uses Antigravity's default. When `ANTIGRAVITY_CONVERSATION_ID` is set,
`antigravity-session start` records a `spawned-by:<id>` tag in the new conversation's annotations (which
`agent-sessions` reports as `spawnedFrom`). If that ID does not already appear in the prompt, it also appends a
short note naming the spawning conversation. Conversations created this way do not auto-wake the caller, and
Antigravity has no detach tool, so spawned Antigravity conversations skip step 2 of the startup checklist. See
[tools.md](tools.md).
