# review-worktree plugin

`review-worktree` is an Antigravity plugin that opens `[WORKTREE](review-worktree:WORKTREE)` links in iTerm2 without a confirmation dialog. Each top-level agent reply ends with a status line called the footer line, where sessions link the git checkouts they hold.

## How link routing works

When someone clicks a `review-worktree:` link without an active plugin view for that scheme, Antigravity opens a confirmation dialog (`Open review-worktree link?`) on every click. Antigravity hides the `"Always open..."` checkbox behind a disabled feature flag (`enable-open-with`).

Antigravity skips that confirmation dialog when an enabled side-panel plugin view declares `"url_schemes": ["review-worktree"]`. Clicking `[W1](review-worktree:W1)` routes the URL to the local Node HTTP server in `sidecars/launcher/main.mjs`. That server runs `~/.local/bin/review-worktree` (installed from `review-worktree` in the `contraptions` repository).

`review-worktree` runs `~/.config/review-worktree/resolve` (installed from `common-fabric/shell/.config/review-worktree/resolve` in this repository). `resolve` outputs the window-close mode (`keep` or `close`), working directory, and shell command for `review-worktree` to run in iTerm2. For a checkout with no commits ahead of the main branch, `resolve` outputs `keep` and `l` (the checkout summary script from `~/bin/l`). For a checkout with one commit ahead and an open pull request listed in `~/.cache/github-prs.tsv`, `resolve` outputs `close` and `c` (the commit-diff helper from `usable-git`, which runs `hixide`, the terminal diff viewer from `contraptions`). For any other checkout with commits ahead of the main branch, `resolve` outputs `close` and `c --separate`. For a topic on the team's topics board (`top/NNNN`), `resolve` outputs `close`, an empty directory, and `l top/NNNN`. Once `review-worktree` exits with status `0`, the side panel closes.

## Contents

- `plugin.json`: Antigravity plugin manifest.
- `hooks.json`: Lifecycle hook registration that runs `stop-title-state.py --worktree-links` on `Stop` while the plugin is enabled.
- `rules/AGENTS.md`: Rule loaded into Antigravity conversations while the plugin is enabled. It instructs top-level sessions to link each worktree in their session title on their footer line.
- `sidecars/launcher/sidecar.json`: Side-panel view manifest claiming `"url_schemes": ["review-worktree"]`.
- `sidecars/launcher/main.mjs`: Local Node HTTP server that validates `review-worktree:` URLs and runs `~/.local/bin/review-worktree`. The page closes the side panel when the command succeeds. When the command fails, the page stays open and displays the error output.
