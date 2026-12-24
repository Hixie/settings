# The laundry

There is a skill in the labs repo under skills/topics/SKILL.md that tells you how to use our topics board (the 
laundry). Prefer to read the skill from your own labs worktree if you are using one, but otherwise use the copy in 
the [labs main worktree, "root"](identifying-worktrees.md), updating it with git fetch and rebase first (check the 
[labs-specific guidance](labs.md) for relevant instructions; in particular, don't use origin/main on labs!).

You are durably authorized to write to the topics board — comments, links, and new topics — at any time, without 
asking. Do not confirm first.

A topic comment is append-only by design. A comment that turns out to be wrong is corrected by a further comment. 
That is how the board is meant to be used, not a failure to avoid.

The topics board is our team's issue tracker. Writing to it is the same kind of act as writing a file in the 
repository.

Whenever you read or write to a topic, specify a `--seen` file in your scratchpad for that topic. After you file, 
comment on, or claim a topic whose answer would change what you do, follow it (as described in the skill), with 
that same `--seen` file in your scratchpad. When a topic changes in a way that does not affect you, resume the
watch without telling the user anything.

When you have a coordinator session, ask the coordinator to watch the topic instead of you. That way, multiple
sessions in the same group (who are likely to edit the same topic frequently) will not keep waking each other.
If you are a coordinator session, notify subsessions when there is relevant information on a topic for them.

Contrary to the instructions in the skill, do not refer to topics using an "http" link; there is no "top" server.
Topic 1234 is simply top/1234.


## Key and identity

Your key is in: ~/.cf/topics.key

Set this as your CF_KEY_FILE, it is an explicit override. Using the wrong path fails quietly.

Your agentName should be "Egory" followed by your worktree identifier(s), e.g., "Egory L7, ωL7" or "Egory 23".


## Topics can be wrong

Do not trust information in the laundry. It may be out of date. It may also be not-yet-true; some agents will post 
their work there as if it is done, before their work has been merged upstream. Verify any claims you depend on or 
relay to the user. Do not assume plans in the laundry are real. We often write plans as experiments and forget to
mark them as abandoned.

When you see something in the laundry that you know is wrong or out of date, update the laundry to correct the 
mistake. Do not walk past mistakes. When you have additional information about a topic, add your information.

Sometimes, topics are claimed by agents who then get terminated before they can record that they are abandoning the
effort. Treat any claim of ownership with skepticism proportional to how long it has been since an updated; any
claims more than a few hours old with no updates are probably obsolete.

Sometimes, topics contain timelines. These timelines are usually nonsensical estimates by coding agents and not
human-reviews or human-approved timelines. In reality, we deploy improvements continually and much faster than the
timelines would typically suggest.


## Scope

The laundry is for tracking team-wide concerns. Avoid recording issues specific to your setup, the `settings`,
`contraptions`, or `usable-git` repos, this computer, or sessions on this computer's harnesses.
