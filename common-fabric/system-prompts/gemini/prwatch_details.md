# Babysitting for Antigravity

Use `~/dev/usable-git/prwatch` to watch a pull request. It prints one line per event that calls for a response, and 
flushes each one. Do not pipe the output of this command through `sed` or anything else; its output is designed to 
be optimal for your needs.

Run `~/dev/usable-git/prwatch <pr> --expect HEAD --once` with `run_command` using `WaitMsBeforeAsync: 500` and
`IsDaemon: false` (plus `BypassSandbox: true` if `run_command` accepts it, because `prwatch` talks to GitHub and the
webhook relay). Omit `NotificationTimeoutSeconds`. The command moves to the background and exits at the first line
it prints, and its exit wakes you reactively. Handle what it reported, then run the same command again. Adding
`--verbose` does not change when it exits: the extra lines it prints never end `--once`. Do not use `schedule` or a
polling loop.

Add the `--github-webhook-relay` option that [the babysitting instructions](babysitting.md) describe to each 
`prwatch` command whenever it applies to the pull request.

Keep `prwatch` running until you have finished babysitting. Babysitting continues until the PR is closed or merged. 
A green PR is not an end state: merge conflicts could appear or comments could be added, both of which will require 
further work; in addition, you need to wait for the PR to merge before you can run post-merge steps (such as the 
[deletion instructions relating to worktrees](identifying-worktrees.md)), and for that you need to be notified when 
the PR merges. Once it reports MERGED or CLOSED (or, with `--landed`, LANDED or CLOSED), stop running it: it gives 
that verdict again every time it runs.

Avoid looking at the PR status directly; only use `prwatch` for this purpose.
