# Antigravity-specific session-spawning instructions

When spawning a new user-visible conversation, run `~/bin/antigravity-session start --title "WORKTREES: CATEGORY
SUMMARY" --prompt-file FILE` (with `BypassSandbox: true` immediately if `run_command` accepts it; omit
`BypassSandbox` when absent, such as in Turbo mode). Pass `--model MODEL` when a specific model is needed; otherwise
`CreateConversation` uses Antigravity's default. When `ANTIGRAVITY_CONVERSATION_ID` is set and does not already
appear in the prompt, `antigravity-session start` appends a short note with the spawning conversation ID.
Conversations created this way do not auto-wake the caller, and Antigravity has no detach tool, so spawned
Antigravity conversations skip step 2 of the startup checklist. See [tools.md](tools.md).
