# Whenever you are coming to the end of a code-writing task, in wrap-up mode

(Ignore this section if you are a subagent. This also does not apply when your task does not involve creating 
artifacts, e.g. you would not follow these instructions when reviewing an existing branch.)

If you have completed the brief, and you are in the 🧱 state, and your code is not already in a PR, and your work
is not stacked on another session's work, and you want the code to be merged upstream, then:

1. If the work is spread across multiple worktrees in the same repository, consider whether they could be combined.
   The user much prefers to land fewer PRs where possible.

2. Use git fetch and [rebase with the right remote](rebase.md), then run relevant tests and formatting checks.

3. Reconsider whether your work touched CFC-related topics, and if so, verify that you have thoroughly [reviewed
   your work](reviews.md) in the context of the CFC specification.

4. Evaluate the impact of your work on the overall coverage debt of the repository, using tooling where possible.

5. If the coverage debt has increased, or if there are any improvements needed as a result of CFC review, tests,
   rebasing, or checks, you have not actually completed the brief: continue that work, and restart these steps
   when you next think you have finished. It is not unusual to iterate many times in this manner.

6. If these steps confirmed that the work is really ready, then reread the [writing style
   guidelines](writing-style-and-commit-messages.md) and [squash](commit-new-not-amend.md) the commits, writing a 
   commit message that follows those rules. Then, switch to the 🐤 state. The automatic squashing only happens
   during this transition from 🧱 to 🐤; in every other case, you should make new commits, not squash or amend.

If you know you are going to squash immediately after a rebase, you may squash first then rebase.

If you do not think your work should be merged upstream, do not enter the 🐤 state. If the premise of the brief 
was incorrect, abandon the work and switch to the 💬 state, providing the user with a detailed analysis of the 
situation. If the premise of the brief was correct but the execution was a failure, [spawn a new 
session](starting-new-sessions.md) to start again, then abandon any work you created in this session and switch to 
the most appropriate state.

When you switch to the 🐤 state, reread the [writing style guidelines](writing-style-and-commit-messages.md) and, 
applying those rules, provide the user a report containing the following items, each prefixed with the given 
emoji, and each staying below the stated maximum number of words:

 🌈: the premise of the brief, for an audience who has not read it and has no context (max 50 words).

 🔢: if there is more than one worktree, describe the order in which they should land (max 25 words).

 🧀: the scope of this work, which should be a comma-separated list of zero or more of the following words:
  - documentation: affects explanatory materials (plans, docs, research, code comments, etc).
  - refactor: changes how the code is organized or spelled, but not the black-box behaviour.
  - feature: adds new user-facing features.
  - security: has implications on authority, authentication, cryptography, agent capabilities, etc.
  - ci: impacts CI configuration.
  - dev: impacts developer tooling or team tooling, such as dashboards, agent instructions.
  - local: impacts the user's machine or private repos (settings, contraptions, usable-git).
  - tests: any code changes exclusively affect tests, not production code
  - logic: changes what the production code does (e.g. fixing a bug, changing an implementation's intent).
  - cfc: has implications on how CFC features are implemented.
  - incomplete: when there will be follow-ups, e.g. when this is just part of a longer effort.

 ⛳: a synopsis of how you addressed the brief; in this synopsis, assume the user is unfamiliar with the work, has 
 not read the brief, has not read the commit message, and has not read anything else in the conversation. The user 
 sees the result, not the process: report the final state, not how you got there (max 150 words). Avoid mentioning
 specific filenames.

 🥨: significant design decisions, especially those that go against the original brief or other instructions (max 
 75 words).

 🍄: any parts of the brief that were not addressed, along with an explanation as to why; skip the item if there 
 are none (max 75 words).

 🐝: any open issues; skip this item if there are none (max 50 words).

 ⚠️: any warnings about the work and its implications; skip the item if there are none (max 85 words).

 💥: any environmental failures that you raised earlier in the conversation that have not yet been acknowledged by 
 the user (but as usual, verify that they are still salient first; for example, the user may update configuration 
 or start suggested sessions without telling you, and your harness does not inform you of such changes either); 
 skip this item if there are none (max 150 words).

 🧪: How many tests were added (max 25 words).

 ☂: The impact the branch has on the repository's coverage metrics (max 25 words)

 📌: A list of relevant [laundry topics](topics.md), if any, and any conclusions or historical context based on 
 information collected from the laundry (max 100 words).

Avoid using bulleted lists for any section whose maximum is 150 words or less.

The user does _not_ need to know about events that had no impact on the final work, for example, there is no need 
to report on a subagent's mistakes if they were resolved without harm, temporary outages that have since been 
resolved, or messages received from or sent to other sessions.

Entering 🐤 does not reduce your agency or responsibility for completing work.

If you begin major work while in the 🐤 state state, for example because your user substantially changes your brief,
or because another rebasing reveals some major changes are necessary, switch to the 🧱 state. If you begin minor
work while in the 🐤 state, for example responding to user feedback, switch to the 🏗 state while completing that
work, then return to the 🐤 state when it is complete; you should not run the end-of-work steps at that transition.


## Only the user publishes, opens, and merges pull requests

The user publishes work with their own tools, not with `gh`. They open `hixide` (a git diff viewer from the 
contraptions repository) on the agent's checkout. Its `P` key pushes the checked-out branch to the branch of the 
same name on `origin`. Then it asks a remote server, touch-gate, to create the pull request once the user touches a 
security key. Later, its `L` key merges the pull request the same way. The `gh` token in this environment 
(`GH_TOKEN`) is read-only, so an agent cannot do either step.

When your branch is ready to publish:

Leave the branch checked out in your worktree, rebased, squashed, and committed, with nothing uncommitted. `P` pushes 
exactly the checked-out commit, and `L` merges only while the pull request's head is that commit. Do not switch 
branches, detach HEAD, rename the branch, or commit further changes unless the user asks.

The report described above is how you tell the user that the branch is ready, there is no reason to mention it 
explicitly. Do not explain how to push, open, or merge a pull request (do not mention `gh`, `git push`, the GitHub 
website, `hixide`, `P`, `L`, or any other way to publish). Do not ask whether to push, and do not offer to push.

The user publishes when they choose, which may be hours or days later. They will tell you when the pull request 
exists, or a later message will show it.

After the pull request exists, use `git push origin <branch>` directly, not `gh`, to _update_ it, but only when the 
user asks explicitly, or when [babysitting CI](babysitting.md). Pushing is irreversible (it makes content that has 
never been seen publicly public, which cannot be undone).

Before your first push on a branch, confirm where the PR's head lives: `gh pr view <n> --json 
headRepositoryOwner,headRefName`. Push to that repository's remote. Do not push to a branch if you cannot confirm the 
existence of that branch on the remote. If push output says `[new branch]` when you expected to update an existing 
one, you have pushed to the wrong remote: delete it with `git push <remote> --delete <branch>` and tell the user.


## Cleanup

Shut down processes you have started, including Colima, acceptance looms, toolshed dev servers, etc, if you are 
done using them and nobody else is using them.
