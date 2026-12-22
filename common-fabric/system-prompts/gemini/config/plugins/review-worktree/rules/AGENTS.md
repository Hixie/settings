# Worktree review links on the footer line

(Ignore this section if you are a subagent.)

Whenever your session title lists one or more worktrees (ignoring `#NNNN` pull
request numbers), include a `[WORKTREE](review-worktree:WORKTREE)` Markdown link
on your FOOTER LINE for each worktree in your session title (for example,
`🐤 0x011C [W1](review-worktree:W1) [ℂW1](review-worktree:ℂW1)`). Use canonical
worktree identifiers (`[infra](review-worktree:infra)` for `Infra`,
`[web-weaver](review-worktree:web-weaver)` for `Web`,
`[weaver](review-worktree:weaver)` for `commonfabric-weaver`, and
`[W1](review-worktree:W1)` for `labs-W1`).

In chat replies to the user, when you mention a topic on the team's topics board
(`top/NNNN`), you may link it as `[top/NNNN](review-worktree:top/NNNN)` so
clicking the link opens that topic in iTerm2. Do not put `review-worktree:`
links in commit messages, repository files, or comments posted to the topics
board.
