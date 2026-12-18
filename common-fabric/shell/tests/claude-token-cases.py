#!/usr/bin/env python3
"""Cases for bin/claude-token and the claude function in .zshrc.

Run it with no arguments. It creates a temporary home directory holding
.zshrc, bin/claude-token, a desktop app config.json naming an account, and
stub security and claude commands that keep the keychain in files, then checks
which token claude-token saves and prints and which token and settings file
the claude function passes to claude. The exit status is 0 when every case
passes and 1 otherwise.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

SHELL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ACCOUNT = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"

# Saves and finds passwords as files named after the account and service.
STUB_SECURITY = """#!/bin/sh
command=$1; shift
while [ $# -gt 0 ]; do
  case $1 in
    -a) account=$2; shift ;;
    -s) service=$2; shift ;;
    -l) shift ;;
    -w) reveal=1 ;;
  esac
  shift
done
file="$HOME/keychain/$service.$account"
case $command in
  find-generic-password) [ -n "$reveal" ] && [ -f "$file" ] && cat "$file" || exit 44 ;;
  add-generic-password) mkdir -p "$HOME/keychain"; read -r password; echo "$password" > "$file" ;;
esac
"""

STUB_CLAUDE = """#!/bin/sh
echo "claude ${CLAUDE_CODE_OAUTH_TOKEN-unset} $*"
"""


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


def run(home, args, stdin=""):
    env = {
        "HOME": home,
        "PATH": os.pathsep.join((os.path.join(home, "stubs"), "/usr/bin", "/bin")),
    }
    result = subprocess.run(
        args, input=stdin, capture_output=True, text=True, cwd=home, env=env
    )
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def set_account(home, account):
    write(
        os.path.join(home, "Library/Application Support/Claude/config.json"),
        json.dumps({"lastKnownAccountUuid": account, "other": None}),
    )


def main():
    failures = 0
    with tempfile.TemporaryDirectory() as directory:
        home = os.path.realpath(directory)
        shutil.copyfile(os.path.join(SHELL, ".zshrc"), os.path.join(home, ".zshrc"))
        tool = os.path.join(home, "bin/claude-token")
        write(tool, open(os.path.join(SHELL, "bin/claude-token")).read(), 0o755)
        write(os.path.join(home, "stubs/security"), STUB_SECURITY, 0o755)
        write(os.path.join(home, "stubs/claude"), STUB_CLAUDE, 0o755)
        function = ["zsh", "-f", "-c", "source ~/.zshrc; claude a 'b c'"]
        settings = "--settings " + os.path.join(home, ".claude/cli-settings.json")

        def check(name, args, expected, stdin="", code=0, stderr=""):
            nonlocal failures
            actual = run(home, args, stdin)
            passed = actual == (code, expected, stderr)
            failures += not passed
            print(f"{'PASS' if passed else 'FAIL'} {name}: {actual}")

        check("no desktop config prints nothing", [tool], "")
        check("no desktop config runs claude without a token", function,
              f"claude unset {settings} a b c")
        check("no desktop config refuses to log in", [tool, "login"], "",
              code=1, stderr="The Claude desktop app is not signed in to an account.")

        set_account(home, ACCOUNT)
        check("nothing saved prints nothing", [tool], "")
        check("nothing saved runs claude without a token", function,
              f"claude unset {settings} a b c")
        login = run(home, [tool, "login"], "token-one\n")
        check("login runs setup-token and saves the token", [tool], "token-one")
        passed = login[0] == 0 and "claude unset setup-token" in login[1]
        failures += not passed
        print(f"{'PASS' if passed else 'FAIL'} login output: {login}")
        check("function passes the token", function,
              f"claude token-one {settings} a b c")

        set_account(home, OTHER)
        check("another account has no token", [tool], "")
        check("another account runs claude without a token", function,
              f"claude unset {settings} a b c")
        run(home, [tool, "login"], "token-two\n")
        check("each account keeps its own token", function,
              f"claude token-two {settings} a b c")
        set_account(home, ACCOUNT)
        check("switching back uses the first token", function,
              f"claude token-one {settings} a b c")

        check("unknown argument", [tool, "logout"], "", code=2,
              stderr="usage: claude-token [login]")

        write(os.path.join(home, "Library/Application Support/Claude/config.json"),
              json.dumps({"lastKnownAccountUuid": None}))
        check("signed-out desktop app prints nothing", [tool], "")
        check("signed-out desktop app runs claude without a token", function,
              f"claude unset {settings} a b c")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
