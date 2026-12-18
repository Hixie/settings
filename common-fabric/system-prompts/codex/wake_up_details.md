# Codex-specific peer-waking instructions

Run `~/bin/agent-sessions wake --harness codex`. It lists the sessions that were interrupted or had active 
processes that got interrupted (`wake`), and the sessions that were not interrupted but have been idle for 
more than 12 hours (`reorient`), leaving out paused sessions (⏸️) and the relay hub (🛰️).

Send each `wake` session a message telling it to wake up, and each `reorient` session a message just telling 
it to reorient. Read the last events of each session listed as `unknown` before deciding.

Do not wake Claude and Antigravity sessions.
