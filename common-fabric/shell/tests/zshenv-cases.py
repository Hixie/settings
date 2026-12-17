#!/usr/bin/env python3
"""Cases for .zshenv's agent-shell setup.

Run it with no arguments. It creates a temporary home directory holding
common-fabric/shell/.zshenv and a stub log command, starts zsh in agent and
non-agent modes, and checks whether `log` runs the external command or zsh's
login-watch builtin. The exit status is 0 when every case passes and 1
otherwise.
"""

import os
import shutil
import subprocess
import sys
import tempfile

ZSHENV = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    ".zshenv",
)
STRIPPED_VARS = (
    "ZDOTDIR",
    "CLAUDE_PID",
    "CODEX_SHELL",
    "CODEX_THREAD_ID",
    "ANTIGRAVITY_AGENT",
    "_ANTIGRAVITY_ZSH_COMPAT",
)


def run_zsh(home, extra_env, args, expected_stdout):
    """Run zsh in `home` and check exit status, empty stderr, and stdout."""
    stubs = os.path.join(home, "stubs")
    env = os.environ.copy()
    for key in STRIPPED_VARS:
        env.pop(key, None)
    env["HOME"] = home
    env["GH_TOKEN"] = ""
    env["PATH"] = os.pathsep.join(p for p in (stubs, env.get("PATH", "")) if p)
    env.update(extra_env)
    result = subprocess.run(
        ["zsh", *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        cwd=home,
        env=env,
    )
    if result.returncode != 0 or result.stderr:
        return False, f"exit {result.returncode}: {result.stderr.strip()}"
    actual = result.stdout.strip()
    if actual != expected_stdout:
        return False, f"got {actual!r}, expected {expected_stdout!r}"
    return True, actual


def main():
    failures = 0
    pid = str(os.getpid())
    with tempfile.TemporaryDirectory() as directory:
        home = os.path.realpath(directory)
        shutil.copyfile(ZSHENV, os.path.join(home, ".zshenv"))
        stubs = os.path.join(home, "stubs")
        os.makedirs(stubs)
        stub_log = os.path.join(stubs, "log")
        with open(stub_log, "w") as f:
            f.write("#!/bin/sh\necho \"external:$*\"\n")
        os.chmod(stub_log, 0o755)
        script = os.path.join(home, "check.zsh")
        with open(script, "w") as f:
            f.write("whence -w log\n")

        cases = [
            ("antigravity top-level", {"ANTIGRAVITY_AGENT": "1"},
             ["-c", "whence -w log; log show --last 15m; echo nonexistent*"],
             "log: command\nexternal:show --last 15m\nnonexistent*"),
            ("antigravity function override", {"ANTIGRAVITY_AGENT": "1"},
             ["-c", "log() { echo fn:$*; }; log a b"], "fn:a b"),
            ("antigravity subshell", {"ANTIGRAVITY_AGENT": "1"},
             ["-c", "( log show --last 1m )"], "external:show --last 1m"),
            ("antigravity nested zsh -c", {"ANTIGRAVITY_AGENT": "1"},
             ["-c", "zsh -c 'whence -w log'"], "log: builtin"),
            ("claude top-level", {"CLAUDE_PID": pid},
             ["-c", "whence -w log; log show --last 15m"],
             "log: command\nexternal:show --last 15m"),
            # "; true" stops zsh from tail-execing the inner zsh with the same PPID.
            ("claude nested zsh -c", {"CLAUDE_PID": pid},
             ["-c", "zsh -c 'whence -w log'; true"], "log: builtin"),
            ("claude pid mismatch", {"CLAUDE_PID": "1"},
             ["-c", "whence -w log"], "log: builtin"),
            ("codex non-codex parent", {"CODEX_SHELL": "1"},
             ["-c", "whence -w log"], "log: builtin"),
            ("zsh script", {"ANTIGRAVITY_AGENT": "1"},
             [script], "log: builtin"),
            ("login shell", {"ANTIGRAVITY_AGENT": "1"},
             ["-l", "-c", "whence -w log"], "log: builtin"),
            ("interactive shell skips compat", {"ANTIGRAVITY_AGENT": "1"},
             ["-i", "-c", "[[ -o nonomatch ]] && echo compat || echo zsh"],
             "zsh"),
            ("non-agent zsh -c", {},
             ["-c", "whence -w log"], "log: builtin"),
        ]

        for name, extra_env, args, expected in cases:
            passed, detail = run_zsh(home, extra_env, args, expected)
            failures += not passed
            print(f"{'PASS' if passed else 'FAIL'} {name}: {detail}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
