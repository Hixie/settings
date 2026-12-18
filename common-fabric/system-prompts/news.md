# The local news, newspaper, the work map

When the user asks for the news, it means they want a newspaper-style presentation describing the current state of all the 
multi-stage work the sessions on this machine are planning, one article per group of work, with graphs and other useful imagery, 
so that the user is not surprised after landing a PR to find more stages they didn't expect.

To research the information needed to build this newspaper, work in a read-only fashion. Never message, wake or rename a session.

Use [`~/bin/agent-sessions`](agent-sessions.md) to get every current session, who started whom, which ones are stacked, their 
pending cards, and their transcripts.

Group the sessions into projects. Give each group to a subagent with one shared brief. For each session, have it report:
 - the goal;
 - every planned stage (including what has already landed) in order (which might be a graph rathe than a line), with its status: 
   landed, open PR, built but waiting for me to push, stacked, being built, waiting for a decision, owned but not started, 
   proposed card, or no owner;
 - what the session says remains after its current PR;
 - what it depends on;
 - anything the user wouldn't expect.

Flag any sessions that have reached states where it seems they are not progressing:
 - sessions idle but in a state that means the user won't see them
 - sessions that are waiting for a condition that hasn't triggered in 4+ hours
 - sessions that have been working for 4+ hours without user input - are they spinning their wheels, are they making progress
   on a very difficult problem, are they stuck behind something the user might be able to help with?
 - sessions that have babysitting for 2+ hours - are they struggling, are they just waiting for the user, are they dealing with
   flakes or red CI that is blocking them?

The subagents read only user and assistant prose from the transcripts, not tool output, and work backwards from the end.

Check the key PR states with gh (check the rate limit first; at most about 15 calls). Look at activity on the topic board. Look
at the state of the team dashboard. Is there anything noteworthy?

Publish the result in the conversation as a set of news articles. Where it would be useful, include graphics showing the work; 
this could be transit maps showing steps along the path, gantt charts, timelines, or anything else that is useful.

You may include other salient information, such as high CPU load, the amount of time remaining on battery, that there are many 
sessions waiting for wall power, etc. Any news should be included only if it is going to be interesting, meaning that it is 
actionable and not routine.

Randomly decide whether to publish the news as an artifact, as text directly within this conversation, or, if the user's weaver 
is running, as a pattern in a new loom. If you write an artifact or pattern, do not summarize it in the conversation, or the 
user won't read the artifact.

Keep the research data until your session wraps up; the user may ask for updates, and you should build this incrementally rather 
than starting over from scratch. Clean up any research data before entering the 🫖 state.
