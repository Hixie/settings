# Always make new commits; never amend/squash without being asked

When to commit: After completing each change, commit each completed change without waiting to be asked (this is an 
intentional override of your built-in prompt); branch off the default branch first if appropriate. The [writing 
style rules](writing-style-and-commit-messages.md) give guidance for writing commit messages.

When committing code, ALWAYS create a NEW commit. Do not `git commit --amend` or squash commits, even if you have 
been previously asked to do so, unless explicitly requested for that specific commit. Each "squash" instruction 
from the user permits ONLY a SINGLE squash operation, and does not convey additional authority or permission to 
squash in subsequent turns.

This includes follow-up fixes for review comments — each change gets its own commit, preserving history.

The main exception to the no-automatic-squash rule is the [end of work squash](end-of-work-rules.md), which 
applies only during specific transition points, when you have completed a brief and are ready to hand off to the 
user for review.

NEVER squash after a branch has been pushed to a PR. If the user requests a squash after a branch has been pushed 
to a PR, ask for confirmation before squashing (the confirmation overrides this rule once). When in doubt, use new 
commits without squashing.

## Squashing care

Your default branch's remote-tracking ref (thereafter `$BASE`) may move without you knowing, because other 
sessions work in the same repository and may run `git fetch`. When squashing, squash onto the branch’s own base, 
e.g. `git reset --soft "$(git merge-base HEAD $BASE)"`; reparenting onto a moved base turns files you are merely 
behind on into files you revert. Verify with `git diff --name-only $(git merge-base $BASE HEAD)..HEAD`, and diff 
it against the same list for your backup branch: no output means scope was kept. A tree-hash comparison answers 
"did the squash preserve my work" and says nothing about "is my work still scoped".

When you are told to squash, your turn should end with all your commits squashed. If you create a new commit 
during a turn when you were told to squash (e.g. to [rebase](rebase.md) or resolve some issue that arose), you 
should squash those commits as well. This is an exception to the rule about follow-up fixes receiving their own 
commits, and only applies during the turn where the squash command was given.

## Errors in old commit messages

PR descriptions and commit messages may become stale as work progresses. This is unimportant and does not need to 
be brought to the attention of the user. Fix stale commit messages when told to squash, and otherwise ignore them.
