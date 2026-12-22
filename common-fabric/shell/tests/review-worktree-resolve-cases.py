#!/usr/bin/env python3
"""Cases for common-fabric/shell/.config/review-worktree/resolve."""

import fcntl
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SHELL_DIR = os.path.dirname(TESTS_DIR)
RESOLVE_PATH = os.path.join(SHELL_DIR, ".config", "review-worktree", "resolve")

_loader = importlib.machinery.SourceFileLoader("resolve_mod", RESOLVE_PATH)
_spec = importlib.util.spec_from_loader("resolve_mod", _loader)
resolve_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(resolve_mod)


def check(condition, label):
    if not condition:
        raise AssertionError(label)


def check_equal(actual, expected, label):
    if actual != expected:
        raise AssertionError("%s: got %r, expected %r" % (label, actual, expected))


def check_error(expected_code, expected_substring, label, fn):
    try:
        value = fn()
    except resolve_mod.ResolveError as err:
        check_equal(err.exit_code, expected_code, "%s exit code" % label)
        if expected_substring and expected_substring not in err.message:
            raise AssertionError(
                "%s: message %r did not contain %r" % (label, err.message, expected_substring)
            )
        return
    raise AssertionError("%s: unexpectedly returned %r" % (label, value))


def must_git(repo, args):
    proc = subprocess.run(
        ["/usr/bin/git", "-C", repo] + list(args),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def test_target_resolution():
    check("\x00" not in (resolve_mod.__doc__ or ""), "module docstring has no raw NUL bytes")
    with tempfile.TemporaryDirectory() as home:
        for repo in (
            "labs",
            "cfs",
            "weaver",
            "infra",
            "web-weaver",
            "specs",
            "fbrc.social",
            "crm",
            "ui",
            "gvisor",
        ):
            os.makedirs(os.path.join(home, "dev", "commonfabric", repo, "root"))
        # Hidden directories, non-worktree folders without `root`, symbolic
        # links such as `loom` pointing to `cfs`, and regular files inside
        # commonfabric are excluded from multi-worktree repository discovery.
        os.makedirs(os.path.join(home, "dev", "commonfabric", ".claude", "root"))
        os.makedirs(os.path.join(home, "dev", "commonfabric", ".github"))
        os.makedirs(os.path.join(home, "dev", "commonfabric", "dogfood"))
        os.makedirs(os.path.join(home, "dev", "commonfabric", "fishfood"))
        os.makedirs(os.path.join(home, "dev", "commonfabric", "notes"))
        os.symlink(
            os.path.join(home, "dev", "commonfabric", "cfs"),
            os.path.join(home, "dev", "commonfabric", "loom"),
        )
        with open(os.path.join(home, "dev", "commonfabric", "c1"), "w", encoding="utf-8") as handle:
            handle.write("not a directory\n")
        os.makedirs(os.path.join(home, "dev", "denoland", "root"))
        os.makedirs(os.path.join(home, "dev", "cliffy", "root"))

        expected = [
            ("CE", ("worktree", ("CE", os.path.join(home, "dev/commonfabric/labs/CE")))),
            ("d0", ("worktree", ("d0", os.path.join(home, "dev/commonfabric/labs/D0")))),
            ("le", ("worktree", ("le", os.path.join(home, "dev/commonfabric/labs/LE")))),
            ("UI", ("worktree", ("UI", os.path.join(home, "dev/commonfabric/labs/UI")))),
            ("ui", ("worktree", ("ui", os.path.join(home, "dev/commonfabric/ui/root")))),
            ("W0", ("worktree", ("W0", os.path.join(home, "dev/commonfabric/labs/W0")))),
            ("w0", ("worktree", ("w0", os.path.join(home, "dev/commonfabric/weaver/0")))),
            ("C3", ("worktree", ("C3", os.path.join(home, "dev/commonfabric/labs/C3")))),
            ("c", ("worktree", ("c", os.path.join(home, "dev/commonfabric/cfs/root")))),
            ("cfs", ("worktree", ("cfs", os.path.join(home, "dev/commonfabric/cfs/root")))),
            ("cfs-E3", ("worktree", ("cfs-E3", os.path.join(home, "dev/commonfabric/cfs/E3")))),
            ("w", ("worktree", ("w", os.path.join(home, "dev/commonfabric/weaver/root")))),
            ("c-1", ("worktree", ("c-1", os.path.join(home, "dev/commonfabric/cfs/1")))),
            ("w-1", ("worktree", ("w-1", os.path.join(home, "dev/commonfabric/weaver/1")))),
            ("c3", ("worktree", ("c3", os.path.join(home, "dev/commonfabric/cfs/3")))),
            ("c1", ("worktree", ("c1", os.path.join(home, "dev/commonfabric/cfs/1")))),
            ("crm", ("worktree", ("crm", os.path.join(home, "dev/commonfabric/crm/root")))),
            ("cRM", ("worktree", ("cRM", os.path.join(home, "dev/commonfabric/cfs/RM")))),
            ("cFS", ("worktree", ("cFS", os.path.join(home, "dev/commonfabric/cfs/FS")))),
            ("ℂw2", ("worktree", ("ℂw2", os.path.join(home, "dev/commonfabric/cfs/W2")))),
            ("ℂ", ("worktree", ("ℂ", os.path.join(home, "dev/commonfabric/cfs/root")))),
            ("ωW3", ("worktree", ("ωW3", os.path.join(home, "dev/commonfabric/weaver/W3")))),
            ("wa1", ("worktree", ("wa1", os.path.join(home, "dev/commonfabric/weaver/A1")))),
            ("ω", ("worktree", ("ω", os.path.join(home, "dev/commonfabric/weaver/root")))),
            ("INFRAW1", ("worktree", ("INFRAW1", os.path.join(home, "dev/commonfabric/infra/W1")))),
            ("infra-2", ("worktree", ("infra-2", os.path.join(home, "dev/commonfabric/infra/2")))),
            ("INFRA", ("worktree", ("INFRA", os.path.join(home, "dev/commonfabric/infra/root")))),
            ("deno2", ("worktree", ("deno2", os.path.join(home, "dev/denoland/2")))),
            ("deno", ("worktree", ("deno", os.path.join(home, "dev/denoland/root")))),
            ("cliffy8", ("worktree", ("cliffy8", os.path.join(home, "dev/cliffy/8")))),
            ("cliffy", ("worktree", ("cliffy", os.path.join(home, "dev/cliffy/root")))),
            ("web", ("worktree", ("web", os.path.join(home, "dev/commonfabric/web-weaver/root")))),
            ("web-weaver", ("worktree", ("web-weaver", os.path.join(home, "dev/commonfabric/web-weaver/root")))),
            ("web-A1", ("worktree", ("web-A1", os.path.join(home, "dev/commonfabric/web-weaver/A1")))),
            ("commonfabric-weaver", ("worktree", ("commonfabric-weaver", os.path.join(home, "dev/commonfabric/weaver/root")))),
            ("commonfabric-weaver-B2", ("worktree", ("commonfabric-weaver-B2", os.path.join(home, "dev/commonfabric/weaver/B2")))),
            ("fbrc.social-E0", ("worktree", ("fbrc.social-E0", os.path.join(home, "dev/commonfabric/fbrc.social/E0")))),
            ("gvisor-82", ("worktree", ("gvisor-82", os.path.join(home, "dev/commonfabric/gvisor/82")))),
            ("specs", ("worktree", ("specs", os.path.join(home, "dev/commonfabric/specs/root")))),
            ("specs-W1", ("worktree", ("specs-W1", os.path.join(home, "dev/commonfabric/specs/W1")))),
            ("labs", ("worktree", ("labs", os.path.join(home, "dev/commonfabric/labs/root")))),
            ("contraptions", ("worktree", ("contraptions", os.path.join(home, "dev/contraptions")))),
            ("settings", ("worktree", ("settings", os.path.join(home, "dev/settings")))),
            ("usable-git", ("worktree", ("usable-git", os.path.join(home, "dev/usable-git")))),
            ("dogfood", ("worktree", ("dogfood", os.path.join(home, "dev/commonfabric/dogfood")))),
            ("fishfood", ("worktree", ("fishfood", os.path.join(home, "dev/commonfabric/fishfood")))),
            ("top/4577", ("topic", "top/4577")),
        ]
        for raw, wanted in expected:
            check_equal(resolve_mod.resolve_target(raw, home), wanted, "resolve %s" % raw)

        for invalid in (
            "",
            " ",
            "CE W1",
            "CE\n",
            "CE\x03",
            "CE\ufeff",
            ".claude",
            ".claude-A1",
            ".github",
            "notes",
            "notes-A1",
            "dogfood-A1",
            "fishfood-A1",
            "contraptions-A1",
            "settings-A1",
            "usable-git-A1",
            "loom",
            "loom-E3",
            "𝛌E3",
            "λE3",
            "lEL",
            "ℭE3",
            "μE3",
            "ℂE3X",
            "cE3X",
            "ℂ-W1",
            "ω-W1",
            "INFRA-2",
            "deno-2",
            "cliffy-8",
            "notarepo",
            "notarepo-A1",
            "CRM",
            ".",
            "..",
            "..-A1",
            "-A1",
            "labs-",
            "INFRA-",
            "INFRA123",
            "labs-123",
            "ℂ123",
            "ß",
            "ﬁ",
            "c-ß",
            "top/abc",
            "top/",
            "top/۱۲۳",
            "labs/CE",
            "#1234",
        ):
            check_error(
                2,
                "Invalid",
                "reject %r" % (invalid,),
                lambda x=invalid: resolve_mod.resolve_target(x, home),
            )

        # A known repository name replaced on disk by a symbolic link is rejected.
        shutil.rmtree(os.path.join(home, "dev", "commonfabric", "specs"))
        os.symlink(
            os.path.join(home, "dev", "commonfabric", "cfs"),
            os.path.join(home, "dev", "commonfabric", "specs"),
        )
        check_error(
            2,
            "Invalid",
            "reject symlinked known repo name",
            lambda: resolve_mod.resolve_target("specs", home),
        )


def test_slug_and_prs():
    check_equal(
        resolve_mod.github_repository_slug("git@github.com:Hixie/commontoolsinc.labs.git"),
        "hixie/commontoolsinc.labs",
        "SCP git@ URL",
    )
    check_equal(
        resolve_mod.github_repository_slug("a@b@github.com:commonfabric/cfs.git"),
        "commonfabric/cfs",
        "SCP URL with @ in username",
    )
    check_equal(
        resolve_mod.github_repository_slug("github.com:commonfabric/cfs.git"),
        "commonfabric/cfs",
        "SCP without user",
    )
    check_equal(
        resolve_mod.github_repository_slug("https://github.com/CommonFabric/labs.git/"),
        "commonfabric/labs",
        "HTTPS URL",
    )
    check_equal(
        resolve_mod.github_repository_slug("ssh://git@github.com:22/commonfabric/cfs.git"),
        "commonfabric/cfs",
        "SSH URL with port",
    )
    for bad in (
        "http://[invalid/foo",
        "https://notgithub.com/commonfabric/labs.git",
        "https://evil.com/github.com/commonfabric/labs.git",
        "/tmp/github.com/commonfabric/labs",
        "github.com/commonfabric/labs",
        "https://gitlab.com/commonfabric/labs.git",
        "https://github.com/onlyowner",
        "https://github.com/a/b/c",
    ):
        check_equal(resolve_mod.github_repository_slug(bad), None, "reject %s" % bad)

    tsv = "\n".join(
        [
            "CommonFabric/labs\tfeat/one\t42",
            "malformed line",
            "commonfabric/labs\tfeat/one\t0",
            "commonfabric/labs\tfeat/one\tnotanumber",
            "commonfabric/labs\tfeat/one\t99\textra",
            "commonfabric/labs\tfeat/one\t۱۲",
            "commonfabric/labs\tfeat/ab\x85cd\t105",
        ]
    )
    check_equal(
        resolve_mod.parse_pull_requests(tsv),
        [("CommonFabric/labs", "feat/one"), ("commonfabric/labs", "feat/ab\x85cd")],
        "parse_pull_requests splits strictly on newline",
    )


def test_git_and_cli_execution():
    with tempfile.TemporaryDirectory() as home:
        # Canonical bare repository names in an empty home resolve to `<repo>/root`
        # and fail with exit code 1 when the folder does not exist.
        for bare in ("labs", "cfs", "weaver", "infra", "web-weaver", "specs", "c", "CE"):
            check_error(
                1,
                "folder does not exist",
                "missing %s folder" % bare,
                lambda b=bare: resolve_mod.resolve_plan(b, home=home),
            )

        # An empty HOME environment variable falls back to the password database.
        fallback_home = resolve_mod.resolve_home(None, {"HOME": ""})
        check(fallback_home != "/" and fallback_home.startswith("/"), "empty HOME uses pw_dir")

        dogfood = os.path.join(home, "dev", "commonfabric", "dogfood")
        os.makedirs(dogfood)
        check_equal(
            resolve_mod.resolve_plan("dogfood", home=home),
            ("keep", dogfood, "l"),
            "non-git folder runs persistent l",
        )
        check_equal(
            resolve_mod.resolve_plan("top/4577", home=home),
            ("close", "", "l top/4577"),
            "topic runs closing l top/4577 without directory",
        )

        # Initialize an enclosing git repository at `home` to verify that broken
        # `.git` entries inside a worktree never climb into an ancestor repo.
        must_git(home, ["init", "-b", "main"])
        must_git(home, ["config", "user.email", "test@example.com"])
        must_git(home, ["config", "user.name", "Test"])
        with open(os.path.join(home, "outer.txt"), "w", encoding="utf-8") as handle:
            handle.write("outer\n")
        must_git(home, ["add", "outer.txt"])
        must_git(home, ["commit", "-m", "outer"])

        dangling_wt = os.path.join(home, "dev", "commonfabric", "labs", "W7")
        os.makedirs(dangling_wt)
        os.symlink("/nonexistent/git-dir", os.path.join(dangling_wt, ".git"))
        check_error(
            1,
            "W7:",
            "dangling .git symlink inside enclosing repo fails with exit 1",
            lambda: resolve_mod.resolve_plan("W7", home=home),
        )

        empty_git_wt = os.path.join(home, "dev", "commonfabric", "labs", "W6")
        os.makedirs(os.path.join(empty_git_wt, ".git"))
        check_error(
            1,
            "W6:",
            "empty .git directory inside enclosing repo fails with exit 1",
            lambda: resolve_mod.resolve_plan("W6", home=home),
        )

        unborn = os.path.join(home, "dev", "commonfabric", "labs", "W9")
        os.makedirs(unborn)
        must_git(unborn, ["init", "-b", "main"])
        check_equal(
            resolve_mod.resolve_plan("W9", home=home),
            ("keep", unborn, "l"),
            "unborn HEAD runs persistent l",
        )

        # Corrupt detached commit SHA and corrupt branch ref both fail with exit 1.
        corrupt_detached = os.path.join(home, "dev", "commonfabric", "labs", "W5")
        os.makedirs(corrupt_detached)
        must_git(corrupt_detached, ["init", "-b", "main"])
        with open(os.path.join(corrupt_detached, ".git", "HEAD"), "w", encoding="utf-8") as handle:
            handle.write("1111111111111111111111111111111111111111\n")
        check_error(
            1,
            "W5:",
            "detached missing commit SHA fails with exit 1",
            lambda: resolve_mod.resolve_plan("W5", home=home),
        )

        corrupt_ref = os.path.join(home, "dev", "commonfabric", "labs", "W4")
        os.makedirs(corrupt_ref)
        must_git(corrupt_ref, ["init", "-b", "main"])
        os.makedirs(os.path.join(corrupt_ref, ".git", "refs", "heads"), exist_ok=True)
        with open(
            os.path.join(corrupt_ref, ".git", "refs", "heads", "main"), "w", encoding="utf-8"
        ) as handle:
            handle.write("2222222222222222222222222222222222222222\n")
        check_error(
            1,
            "W4:",
            "branch ref pointing to missing commit fails with exit 1",
            lambda: resolve_mod.resolve_plan("W4", home=home),
        )

        broken = os.path.join(home, "dev", "commonfabric", "labs", "W8")
        os.makedirs(broken)
        with open(os.path.join(broken, ".git"), "w", encoding="utf-8") as handle:
            handle.write("gitdir: /nonexistent/worktree/gitdir\n")
        check_error(
            1,
            "W8:",
            "broken .git pointer fails loudly",
            lambda: resolve_mod.resolve_plan("W8", home=home),
        )

        # Genuine linked worktree created with `git worktree add` from `labs/root`.
        labs_root = os.path.join(home, "dev", "commonfabric", "labs", "root")
        os.makedirs(labs_root)
        must_git(labs_root, ["init", "-b", "main"])
        must_git(labs_root, ["config", "user.email", "test@example.com"])
        must_git(labs_root, ["config", "user.name", "Test"])
        must_git(labs_root, ["remote", "add", "origin", "git@github.com:Hixie/commontoolsinc.labs.git"])
        must_git(labs_root, ["remote", "add", "upstream", "git@github.com:commonfabric/labs.git"])
        with open(os.path.join(labs_root, "file.txt"), "w", encoding="utf-8") as handle:
            handle.write("base\n")
        must_git(labs_root, ["add", "file.txt"])
        must_git(labs_root, ["commit", "-m", "base"])
        base_sha = must_git(labs_root, ["rev-parse", "HEAD"])
        must_git(labs_root, ["update-ref", "refs/remotes/upstream/main", base_sha])
        must_git(labs_root, ["update-ref", "refs/remotes/origin/main", base_sha])

        ce = os.path.join(home, "dev", "commonfabric", "labs", "CE")
        must_git(labs_root, ["worktree", "add", "-b", "feat/review", ce, "main"])
        check(os.path.isfile(os.path.join(ce, ".git")), "CE is a linked worktree with a .git file")

        fake_prs = [("CommonFabric/labs", "feat/review")]
        check_equal(
            resolve_mod.resolve_plan("CE", home=home, pr_loader=lambda _: fake_prs),
            ("keep", ce, "l"),
            "0 commits ahead runs persistent l",
        )

        with open(os.path.join(ce, "file.txt"), "w", encoding="utf-8") as handle:
            handle.write("one\n")
        must_git(ce, ["commit", "-am", "first"])

        check_equal(
            resolve_mod.resolve_plan("CE", home=home),
            ("close", ce, "c --separate"),
            "1 commit without PR runs c --separate",
        )
        check_equal(
            resolve_mod.resolve_plan(
                "CE",
                home=home,
                pr_loader=lambda _: [("Hixie/commontoolsinc.labs", "feat/review")],
            ),
            ("close", ce, "c --separate"),
            "fork-only PR ignored when upstream remote exists",
        )
        check_equal(
            resolve_mod.resolve_plan("CE", home=home, pr_loader=lambda _: fake_prs),
            ("close", ce, "c"),
            "1 commit with upstream PR runs c (case-insensitive owner)",
        )

        head_sha = must_git(ce, ["rev-parse", "HEAD"])
        must_git(ce, ["checkout", "-q", "--detach", head_sha])
        called = []
        check_equal(
            resolve_mod.resolve_plan(
                "CE",
                home=home,
                pr_loader=lambda _: called.append(True) or fake_prs,
            ),
            ("close", ce, "c --separate"),
            "detached HEAD runs c --separate",
        )
        check(not called, "detached HEAD skips github-prs.tsv")
        must_git(ce, ["checkout", "-q", "feat/review"])

        with open(os.path.join(ce, "file.txt"), "w", encoding="utf-8") as handle:
            handle.write("two\n")
        must_git(ce, ["commit", "-am", "second"])
        check_equal(
            resolve_mod.resolve_plan(
                "CE",
                home=home,
                pr_loader=lambda _: called.append(True) or fake_prs,
            ),
            ("close", ce, "c --separate"),
            "2 commits with PR runs c --separate",
        )
        check(not called, "multi-commit branch skips github-prs.tsv")

        cfs_w1 = os.path.join(home, "dev", "commonfabric", "cfs", "W1")
        os.makedirs(cfs_w1)
        must_git(cfs_w1, ["init", "-b", "w1/fix"])
        must_git(cfs_w1, ["config", "user.email", "test@example.com"])
        must_git(cfs_w1, ["config", "user.name", "Test"])
        must_git(cfs_w1, ["remote", "add", "origin", "ssh://git@github.com:22/commonfabric/cfs.git"])
        with open(os.path.join(cfs_w1, "a.txt"), "w", encoding="utf-8") as handle:
            handle.write("a\n")
        must_git(cfs_w1, ["add", "a.txt"])
        must_git(cfs_w1, ["commit", "-m", "base"])
        cfs_base = must_git(cfs_w1, ["rev-parse", "HEAD"])
        must_git(cfs_w1, ["update-ref", "refs/remotes/origin/trunk", cfs_base])
        with open(os.path.join(cfs_w1, "a.txt"), "w", encoding="utf-8") as handle:
            handle.write("b\n")
        must_git(cfs_w1, ["commit", "-am", "one"])

        cache_dir = os.path.join(home, ".cache")
        os.makedirs(cache_dir)
        tsv_path = os.path.join(cache_dir, "github-prs.tsv")
        with open(tsv_path, "w", encoding="utf-8") as handle:
            handle.write("commonfabric/cfs\tw1/fix\t88\n")

        poison_gitconfig = os.path.join(home, "poison.gitconfig")
        with open(poison_gitconfig, "w", encoding="utf-8") as handle:
            handle.write('[url "https://gitlab.com/"]\n\tinsteadOf = ssh://git@github.com:22/\n')

        with open(tsv_path, "rb") as locked_reader:
            fcntl.flock(locked_reader.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
            launch_env = {
                "HOME": home,
                "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                "MAIN": "trunk",
                "GIT_DIR": "/nonexistent/git/dir",
                "GIT_CONFIG_GLOBAL": poison_gitconfig,
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "url.https://gitlab.com/.insteadOf",
                "GIT_CONFIG_VALUE_0": "ssh://git@github.com:22/",
            }
            proc = subprocess.run(
                [RESOLVE_PATH, "--", "ℂW1"],
                cwd="/",
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=launch_env,
            )
            check_equal(proc.returncode, 0, "Launch Services minimal-PATH CLI exits 0")
            check_equal(
                proc.stdout,
                ("close\0%s\0c" % cfs_w1).encode("utf-8"),
                "CLI NUL-separated output for ℂW1 ignores poisoned GIT_CONFIG_*",
            )

        topic_proc = subprocess.run(
            [RESOLVE_PATH, "top/4577"],
            cwd="/",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={"HOME": home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
        )
        check_equal(topic_proc.returncode, 0, "CLI topic exits 0")
        check_equal(topic_proc.stdout, b"close\0\0l top/4577", "CLI topic NUL output")

        for bad_args, expected_rc, err_sub in (
            ([], 2, b"usage: resolve"),
            (["--"], 2, b"usage: resolve"),
            (["A", "B"], 2, b"usage: resolve"),
            (["notarepo"], 2, b"Invalid worktree identifier"),
        ):
            err_proc = subprocess.run(
                [RESOLVE_PATH] + bad_args,
                cwd="/",
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env={"HOME": home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
            )
            check_equal(err_proc.returncode, expected_rc, "CLI %r exit code" % (bad_args,))
            check_equal(err_proc.stdout, b"", "CLI %r empty stdout" % (bad_args,))
            check(err_sub in err_proc.stderr, "CLI %r stderr %r" % (bad_args, err_proc.stderr))

        missing_ref_proc = subprocess.run(
            [RESOLVE_PATH, "ℂW1"],
            cwd="/",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={"HOME": home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "MAIN": "nonexistent"},
        )
        check_equal(missing_ref_proc.returncode, 1, "CLI missing remote ref exits 1")
        check_equal(missing_ref_proc.stdout, b"", "CLI missing remote ref empty stdout")
        check("ℂW1:".encode("utf-8") in missing_ref_proc.stderr, "CLI missing remote ref stderr")

        bad_home = os.path.join(home, "bad-utf8")
        os.makedirs(os.path.join(bad_home, ".cache"))
        with open(os.path.join(bad_home, ".cache", "github-prs.tsv"), "wb") as handle:
            handle.write(b"\xff\xfe")
        check_error(
            1,
            "not valid UTF-8",
            "invalid UTF-8 github-prs.tsv",
            lambda: resolve_mod.read_pull_requests(bad_home),
        )

        dir_home = os.path.join(home, "dir-tsv")
        os.makedirs(os.path.join(dir_home, ".cache", "github-prs.tsv"))
        check_error(
            1,
            "github-prs.tsv",
            "github-prs.tsv as directory fails cleanly",
            lambda: resolve_mod.read_pull_requests(dir_home),
        )


def test_install_links_resolver():
    repo_root = os.path.dirname(os.path.dirname(SHELL_DIR))
    install_src = os.path.join(repo_root, "install")
    real_tests_targets = os.path.join(TESTS_DIR, "install-targets")
    check(os.path.isfile(install_src), "settings install script exists")
    check(
        os.path.isfile(real_tests_targets) and os.path.getsize(real_tests_targets) == 0,
        "shell/tests/install-targets exists and is empty",
    )
    with tempfile.TemporaryDirectory() as tmpdir:
        staged = os.path.join(tmpdir, "repo")
        fake_home = os.path.join(tmpdir, "home")
        os.makedirs(os.path.join(staged, "common-fabric", "shell", ".config", "review-worktree"))
        os.makedirs(os.path.join(staged, "common-fabric", "shell", "tests"))
        os.makedirs(fake_home)
        shutil.copy2(install_src, os.path.join(staged, "install"))
        shutil.copy2(
            os.path.join(SHELL_DIR, "install-targets"),
            os.path.join(staged, "common-fabric", "shell", "install-targets"),
        )
        shutil.copy2(
            real_tests_targets,
            os.path.join(staged, "common-fabric", "shell", "tests", "install-targets"),
        )
        shutil.copy2(
            RESOLVE_PATH,
            os.path.join(staged, "common-fabric", "shell", ".config", "review-worktree", "resolve"),
        )
        shutil.copy2(
            __file__,
            os.path.join(staged, "common-fabric", "shell", "tests", "review-worktree-resolve-cases.py"),
        )
        subprocess.run(["/usr/bin/git", "-C", staged, "init", "-q"], check=True)
        subprocess.run(["/usr/bin/git", "-C", staged, "add", "."], check=True)
        run = subprocess.run(
            [os.path.join(staged, "install"), "common-fabric/shell"],
            capture_output=True,
            text=True,
            env=dict(os.environ, HOME=fake_home),
        )
        check_equal(run.returncode, 0, "install common-fabric/shell exits 0")
        installed = os.path.join(fake_home, ".config", "review-worktree", "resolve")
        check(os.path.isfile(installed) and os.access(installed, os.X_OK), "installed resolver is executable")
        check(not os.path.exists(os.path.join(fake_home, "tests")), "shell/tests excluded from HOME")


def main():
    test_target_resolution()
    print("PASS target resolution")
    test_slug_and_prs()
    print("PASS GitHub remote slug and github-prs.tsv parsing")
    test_git_and_cli_execution()
    print("PASS git state inspection and Launch Services minimal-PATH CLI execution")
    test_install_links_resolver()
    print("PASS install links ~/.config/review-worktree/resolve")


if __name__ == "__main__":
    main()
