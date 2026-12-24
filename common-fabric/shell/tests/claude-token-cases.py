#!/usr/bin/env python3
"""Cases for bin/claude-token and the claude function in .zshrc.

Run it with no arguments. It creates a temporary home directory holding
.zshrc, bin/claude-token, a desktop app config.json naming an account, and
stub security and claude commands that keep the keychain in files and print a
given claude setup-token output, then checks which token claude-token reads
from that output, saves and prints, what it says when it has no token
saved in the last year, a keychain it cannot read, or a signed-out desktop
app, that it says nothing when the app was never installed, and which token
and settings file the claude function passes to claude. The exit status is 0
when every case passes and 1 otherwise.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

SHELL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ACCOUNT = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"

# Saves and finds passwords as files named after the account and service. The
# file's modification time is the item's modification date. A file named locked
# makes every command fail as a locked keychain would. With -i, it reads one
# command from standard input.
STUB_SECURITY = r"""#!/bin/sh
if [ "$1" = -i ]; then read -r line; eval "set -- $line"; fi
command=$1; shift
while [ $# -gt 0 ]; do
  case $1 in
    -a) account=$2; shift ;;
    -s) service=$2; shift ;;
    -l) shift ;;
    -w) reveal=1; [ $# -gt 1 ] && { password=$2; shift; } ;;
  esac
  shift
done
file="$HOME/keychain/$service.$account"
[ -f "$HOME/keychain/locked" ] && { echo "security: locked" >&2; exit 51; }
case $command in
  find-generic-password)
    [ -f "$file" ] || exit 44
    if [ -n "$reveal" ]; then
      cat "$file"
    else
      echo "    \"mdat\"<timedate>=0x00  \"$(date -u -r "$file" +%Y%m%d%H%M%S)Z\""
    fi ;;
  add-generic-password) mkdir -p "$HOME/keychain"; echo "$password" > "$file" ;;
esac
"""

# Runs the file setup-token in the home directory for claude setup-token.
STUB_CLAUDE = """#!/bin/sh
[ "$1" = setup-token ] && exec sh "$HOME/setup-token"
echo "claude ${CLAUDE_CODE_OAUTH_TOKEN-unset} $*"
"""


def token(character):
    return "sk-ant-oat01-" + character * 93 + "AA"


ONE, TWO, THREE = token("1"), token("2"), token("3")


def transcript(text, status=0, wrap=None):
    """A setup-token script that prints its screens as claude setup-token does
    when writing to a pipe, with text where the token goes, then exits with
    status. With wrap, the token is also coloured and wrapped at that width."""
    if wrap:
        lines = [text[i:i + wrap] for i in range(0, len(text), wrap)]
        text = "\\033[33m" + "\\n ".join(lines) + "\\033[39m"
    welcome = "\\033[?2004hWelcome to Claude Code\\n\\n This will guide you.\\n"
    return (f"printf '{welcome}{welcome}\\n Paste code here if prompted >"
            f"{welcome}\\n Your OAuth token (valid for 1 year):\\n\\n {text}\\n\\n"
            " Store this token securely.\\n'\n"
            f"exit {status}\n")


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
        afterwards = ["zsh", "-f", "-c", "source ~/.zshrc; claude >/dev/null; "
                      "echo ${CLAUDE_CODE_OAUTH_TOKEN-unset}"]
        settings = "--settings " + os.path.join(home, ".claude/cli-settings.json")

        def check(name, args, expected, stdin="", code=0, stderr=""):
            nonlocal failures
            actual = run(home, args, stdin)
            passed = actual == (code, expected, stderr)
            failures += not passed
            print(f"{'PASS' if passed else 'FAIL'} {name}: {actual}")

        def login(text, status=0, wrap=None):
            write(os.path.join(home, "setup-token"), transcript(text, status, wrap))
            return run(home, [tool, "login"])

        signed_out = "The Claude desktop app is not signed in to an account."
        check("no desktop config prints nothing", [tool], "", code=1)
        check("no desktop config runs claude without a token", function,
              f"claude unset {settings} a b c")
        check("no desktop config refuses to log in", [tool, "login"], "",
              code=1, stderr=signed_out)
        check("no desktop config and an unknown argument", [tool, "logout"], "",
              code=2, stderr="usage: claude-token [login]")

        def missing(account):
            return ("No claude command line token was saved in the last year for "
                    f"account {account}, which the Claude desktop app is signed in to. "
                    "Run 'claude-token login' in a terminal to save one.")

        set_account(home, ACCOUNT)
        check("nothing saved says to log in", [tool], "", code=1,
              stderr=missing(ACCOUNT))
        check("nothing saved runs claude without a token", function,
              f"claude unset {settings} a b c", stderr=missing(ACCOUNT))
        unreadable = ("claude-token could not find the token in the output of "
                      "claude setup-token, so it saved nothing. To save it by hand, "
                      "run: security add-generic-password -U -a "
                      f"{ACCOUNT} -s claude-code-oauth-token -l 'Claude Code CLI "
                      "token' -w")
        result = login("sk-ant-oat01-short")
        passed = result[0] == 1 and result[2] == unreadable
        failures += not passed
        print(f"{'PASS' if passed else 'FAIL'} login refuses a short token: {result}")
        result = login(ONE, status=3)
        passed = result[0] == 3 and ONE[:40] in result[1]
        failures += not passed
        print(f"{'PASS' if passed else 'FAIL'} login stops when setup-token fails: {result}")
        write(os.path.join(home, "keychain/locked"), "")
        result = login(ONE)
        passed = result[0] == 51 and "Saved" not in result[1]
        failures += not passed
        print(f"{'PASS' if passed else 'FAIL'} login stops when saving fails: {result}")
        os.remove(os.path.join(home, "keychain/locked"))
        check("nothing was saved by failed logins", [tool], "", code=1,
              stderr=missing(ACCOUNT))
        result = login(ONE)
        passed = result[0] == 0 and result[1].endswith(
            "Saved the token. claude uses it while the desktop app is signed in "
            "to this account.")
        failures += not passed
        print(f"{'PASS' if passed else 'FAIL'} login shows setup-token and saves: {result}")
        check("login reads the token", [tool], ONE)
        check("function passes the token", function,
              f"claude {ONE} {settings} a b c")
        check("function leaves the token unset afterwards", afterwards, "unset")

        set_account(home, OTHER)
        check("another account has no token", [tool], "", code=1,
              stderr=missing(OTHER))
        check("another account runs claude without a token", function,
              f"claude unset {settings} a b c", stderr=missing(OTHER))
        login(TWO, wrap=40)
        check("login reads a coloured token wrapped across lines", [tool], TWO)
        check("each account keeps its own token", function,
              f"claude {TWO} {settings} a b c")
        set_account(home, ACCOUNT)
        check("switching back uses the first token", function,
              f"claude {ONE} {settings} a b c")

        saved = os.path.join(home, f"keychain/claude-code-oauth-token.{ACCOUNT}")
        recent = time.time() - 300 * 86400
        os.utime(saved, (recent, recent))
        check("a token saved 300 days ago is used", function,
              f"claude {ONE} {settings} a b c")
        old = time.time() - 400 * 86400
        os.utime(saved, (old, old))
        check("a token saved 400 days ago has expired", [tool], "", code=1,
              stderr=missing(ACCOUNT))
        check("an expired token runs claude without a token", function,
              f"claude unset {settings} a b c", stderr=missing(ACCOUNT))
        login(THREE)
        check("logging in again replaces an expired token", function,
              f"claude {THREE} {settings} a b c")

        write(os.path.join(home, "keychain/locked"), "")
        check("a locked keychain passes on security's error", [tool], "",
              code=51, stderr="security: locked")
        os.remove(os.path.join(home, "keychain/locked"))

        check("unknown argument", [tool, "logout"], "", code=2,
              stderr="usage: claude-token [login]")
        check("extra argument", [tool, "login", "x"], "", code=2,
              stderr="usage: claude-token [login]")

        write(os.path.join(home, "Library/Application Support/Claude/config.json"),
              json.dumps({"lastKnownAccountUuid": None}))
        check("signed-out desktop app says so", [tool], "", code=1,
              stderr=signed_out)
        check("signed-out desktop app runs claude without a token", function,
              f"claude unset {settings} a b c", stderr=signed_out)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
