# Antigravity-specific peer-waking instructions

Run `~/bin/agent-sessions wake --harness antigravity` (with `BypassSandbox: true` if `run_command` accepts it). Send
`"wake up"` to each `wake` conversation and `"reorient"` to each `reorient` conversation using `send_message` with
the conversation's ID (Antigravity does not require permission-mode switching). Inspect the transcript of each
`unknown` conversation before deciding.
