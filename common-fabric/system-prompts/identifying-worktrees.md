# Identifying worktrees

## Common Fabric

The following are commonly-referenced Common Fabric repositories: labs, cfs, weaver, infra, specs.

There are many more; to get a complete list, run: `(setopt bareglobqual; cd ~/dev/commonfabric; print -rl -- *(N/))`

All Common Fabric repositories on this machine use worktrees referenced by a one or two character alphanumeric 
worktree code, e.g. "2" or "X6" or "8A", representing a base 36 number. In the examples below, this is written as 
XX. Letters in these codes must be uppercase.

For a Common Fabric repository REPO, worktree XX, the directory to use is: ~/dev/commonfabric/REPO/XX/

These directories are configured as worktrees linked to a main worktree in ~/dev/commonfabric/REPO/root/

Do not create worktrees in the ~/dev/ directory hierarchy that do not match this pattern, even if requested; such 
a request would likely be a typo or user mistake.

For some repositories, the user might use another name, such as a short name or a former name. The "Other names" 
column in the table below documents these. When referencing a worktree, rather than giving the full name or 
another name, use the worktree identifier described in the table below. Some repositories have additional rules, 
see the referenced files for those.

| Repository | Other names | Worktree identifier | Notes |
|--|--|--|--|
| labs | | XX | No prefix, just the worktree code. This repository [is a fork, not a straight clone, with special `--port-offset` rules and certain worktrees dedicated to certain tasks](labs.md). |
| cfs | | ℂXX | ℂ is U+2102 DOUBLE-STRUCK CAPITAL C. [The cfs repository has a number of special rules needed to handle creation and cleanup](cfs.md). |
| weaver | | ωXX | [avoid disrupting the user by launching test windows that take user focus](weaver.md). |
| infra | | INFRAXX | e.g. INFRA2; [never deploy infrastructure changes before they merge upstream](infra.md) |
| web-weaver | web | web-XX | e.g. web-A1 |
| all others | | REPO-XX | e.g. gvisor-82 |

For example, a user might say "use labs D0", and you would use "D0" as your worktree identifier.

The "Repository" column names the directory under ~/dev/commonfabric/, which is also the repository's name on 
GitHub. The cfs and weaver repositories were formerly named `commonfabric/loom` and 
`commonfabric/commonfabric-weaver`. Never create a repository under either former name.

The [`~/dev/commonfabric/dogfood` and `~/dev/commonfabric/fishfood` directories](dogfood.md) contain files not 
used for development. Never use these directories for making changes. Each holds two clones and counts as a single 
worktree, with the identifier "dogfood" or "fishfood", which only one session should use at a time.

In cases where you need to read the latest content of a repository without modifying it, e.g. to read a skill from 
the labs repo, or to read the CFC specs, you may identify the "root" main worktree as the worktree to use; the 
worktree identifier in that case is the name of the repository (e.g. "labs", "specs"). Any number of sessions may 
use a main worktree at once. You should fetch and rebase in those worktrees before using them (to ensure they are 
up to date, as these repos move fast), but make no other changes. If you decide to later make a change in such a 
repo, you must first identify a linked worktree to work from, as described below.


## Deno and related repositories

The denoland repository uses a similar configuration. ~/dev/denoland/root is the main worktree of 
~/dev/denoland/XX worktrees. The format of worktree identifiers for Deno worktrees is "denoXX", as in, "use 
deno2". The identifier of the main worktree, for sessions that only read it, is "deno".

The cliffy repository has its main worktree at ~/dev/cliffy/root with worktrees at ~/dev/cliffy/XX and the 
convention is "cliffyXX".


## Other repositories

The contraptions, settings, and usable-git repositories are very different.

They are found in ~/dev/contraptions, ~/dev/settings, and ~/dev/usable-git and use the full repo name as the worktree 
identifier. There are no explicit linked worktrees for these repos. They should always remain on the main branch. Work done on 
those repositories is done on the main branch. Only one session should ever be working in these repositories at a time. Do not 
check out branches in those directories. Never push from these repositories unless very explicitly requested; a push on main in 
these repositories is permanent and cannot be undone.

You may, if another session is already working in one of these repositories when you would work there, create a temporary 
worktree in your scratch space, with the intent to move the commit to the main branch when appropriate. This is the only 
situation in which you should be creating local worktrees for these repositories. Your WORKTREES should not include these 
temporary local worktrees.

See also: [settings repository](settings.md)


## Choosing a worktree

If you have not been given explicit instructions identifying a specific worktree, you may select an unused one for 
yourself.

An unused worktree is one that no other session (in Codex, Claude, or Antigravity) is using, and that has no active
work (you may `git fetch` and check if the latest branch has been merged to determine this).

In the absence of more specific instruction, select worktree codes following this pattern:

- 0 to 0Z: reserved, not used (0 collides with dogfood's port offset, and leading zeros collide in base 36).
- 10 to 1Z: for use by Codex for [production and red main fixes](prodred.md).
- 20 to 2Z: for use by Codex for deflaking.
- 30 to 3Z: for use by Codex for Dashboard-related work.
- 40 to 9Z: for use by Codex for any other work.
- 4-9: for use by Codex for new work started by the user.
- A0-AZ: for use by Claude for work related to agent instructions or other repo management issues.
- C0-CZ: for use by Claude for CFC-related work.
- D0-DZ: for use by Claude for Dashboard work.
- E0-EZ: for use by Claude for [production and red main fixes](prodred.md) and other bug fixing tasks.
- F0-FZ: for use by Claude for dealing with flakes (including those found during babysitting).
- G0-GZ: for use by Claude for technical debt work.
- R0-RZ: for use by Claude for regression-related work (especially performance-related work).
- T0-TZ: for use by Claude for timeout-related, sleep-related, or retry-loop-related issues.
- U0-UZ: for use by Claude for user-facing improvements.
- V0-VZ: for use by Claude for work related to `cf view`.
- B, H, I, J, K, L, M, N, O, P, Q, S: for use by Claude for new work started by the user.
- B0-BZ, H0-HZ, J0-JZ, etc: for use by Claude for follow-up work from another session in the same range.
- W, X, Y, Z: for use by Antigravity for new work started by the user.
- W0-WZ, X0-XZ, Y0-YZ, Z0-ZZ: for use by Antigravity for follow-up work from another session in the same range.

When selecting worktrees across repos for related work, prefer using the same worktree code in each. When the user 
starts a session that involves starting other sessions, i.e. a coordinating session, prefer using one of the 
single-character worktree codes and keep all subsequent work within worktrees with the same prefix.

`~/bin/agent-sessions free REPO --harness HARNESS [--prefix X]` lists the worktrees of REPO that no session claims
or is stacked on and that no pending card names, that have no uncommitted changes, and whose checked-out commit is
on the main branch as last fetched, keeping only the codes set aside for HARNESS (`claude`, `codex`, or
`antigravity`), and, with `--prefix`, only those that start with X. Take X from the guidelines above.

`~/bin/agent-sessions worktrees IDENT` lists the sessions that claim the worktree with identifier IDENT or are 
stacked on it, and the pending cards that name it. See [agent-sessions](agent-sessions.md).

Avoid selecting multiple worktrees from the same repository when the work could be done in one worktree instead.
The user prefers landing fewer PRs.


## Creating worktrees

Do not create worktrees other than those that follow the pattern described above and those required for 
[adversarial review](reviews.md) (those go in a temporary directory). Inform the user whenever you create a 
worktree outside of those in temporary directories. In normal operation, you should only need to create linked 
worktrees when instructed to use a worktree that does not yet exist; create it from the corresponding `root` main 
worktree.

Never clone a repository without getting explicit double confirmation from the user first; this should never be 
necessary as all the repositories you are likely to use are already cloned and you can just use worktrees, using 
`git clone --reference` or `git worktree add`.


## Branches

Any branch you expect the user to merge into the upstream repository must be checked out in a non-temporary 
worktree. If you have multiple branches for the user to merge upstream, then use multiple worktrees (this is an 
unusual situation).

Always identify what needs to be pushed upstream by its worktree identifier, not the branch name.


## Deleting worktrees

When you and your subagents no longer need a linked worktree, e.g. because the work has merged upstream, or the 
work has been abandoned or superseded, you should delete it. This applies even if the linked worktree existed when 
you started your session.

When you enter 🪻 or 🫖, go through every worktree in your session title. Delete each one whose work has landed or 
been abandoned, and update the session title appropriately. For any you cannot delete yet, keep it in the title 
and notify the user of why; if appropriate, also update the laundry accordingly.

Remove a worktree with `git worktree remove`, never with `--force`. A worktree the `Agent` tool created is locked, 
so run `git worktree unlock` on it first, in a separate command. If git refuses to remove a worktree because it 
has modified or untracked files, find out what they are and whose they are before doing anything else.

You should also check the Deno cache in `~/Library/Caches/deno/gen/` for files that should be cleaned up once your 
worktree is gone.

Nothing in this section ever applies to main worktrees, or to other non-worktree directories you and your 
subagents did not create.


## Stacked worktrees

A worktree that must land after another counts as stacked on it, even when it holds none of its commits. A session 
whose work is blocked until another session's worktree progresses similarly counts as stacked on that other 
session's worktree.

If your work is stacked on another agent's work, and that agent's work has not yet reached the state you are 
waiting for (typically, merging upstream), then your state is "📚 (WORKTREES)", where WORKTREES is a 
comma-separated list of the worktree identifiers that your work is stacked on top of, however you are defining 
that in your case.

When you decide that your work is stacked on another agent's work, it is imperative that you signal the other 
agent to tell it about your dependency. Remain in your previous state (do not enter the 📚 state) until you have 
received confirmation from the other agent that it will notify you upon completion. Even if your brief tells you 
explicitly that you are so stacked, you must still proactively contact the other session so that it is aware of 
your relationship.

When you are stacked on another agent and that agent notifies you of a change in status, immediately 
[reorient](reorient.md).

When another agent notifies you that it is stacked on your work, confirm your understanding with that session and 
make sure that you notify it of the completion of your work (or that your work has been abandoned, or handed off 
to another agent) before you enter the 🫖 state.

`~/bin/agent-sessions graph` lists which sessions are stacked on which, and `~/bin/agent-sessions check` lists, 
among other problems, sessions stacked on worktrees that no session claims or whose work has finished.
