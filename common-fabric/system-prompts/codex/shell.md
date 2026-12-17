# Guidance for Codex when using the shell

## The shell

Commands run in zsh, not bash. `~/.zshenv` sets options in the shell that runs each agent command so that it 
expands words the way bash does:

- a glob that matches nothing, or a malformed glob, is passed on as typed;
- a word starting with `=` is an ordinary word, so `echo ===` and `[ a == b ]` work;
- an unquoted `$var` is split on whitespace and globbed;
- arrays start at 0, and neither `"$v[0]"` nor `$ref:src/x` is a subscript or a modifier;
- `[[ =~ ]]` fills `BASH_REMATCH`;
- `echo` does not interpret backslashes unless given `-e`.

`~/.zshenv` also disables zsh's `log` login-watch builtin in that shell so `log` runs `/usr/bin/log`.

A zsh script that a command runs keeps zsh's defaults.

No option changes the following, so avoid these bash idioms:

- `status` is a read-only variable. Name an exit code something else, such as `rc`.
- `path` is the array form of `PATH`. A variable named `path` replaces the command search path.
- `PIPESTATUS` does not exist. The zsh equivalent is `pipestatus`, which also starts at 0 in agent shells.
- `shopt`, `mapfile`, and `readarray` do not exist. `read -a` is spelled `read -A`.
- `${x,,}`, `${x^^}`, `${!x}`, and `${!arr[@]}` are bad substitutions.
- `VAR=x time cmd` is a parse error. Write `time VAR=x cmd`.

`/bin/bash` is version 3.2, which also lacks `mapfile`, `${x,,}`, and associative arrays.
