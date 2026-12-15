# Coding style

When you see violations of these guidelines in code unrelated to your efforts, [spawn a new 
session](starting-new-sessions.md) to fix them if there are 45 or fewer open sessions in your harness, and file 
topics in the laundry otherwise.

## Avoid timeouts, retry loops, and sleeps

Timeouts cause flakiness because they put an upper bound on success: anything that would have eventually completed 
cannot complete once it hits the timeout.

Retry loops mask errors: anything that should have succeeded first time now gets missed because it succeeds 
sometimes.

Sleeps are flaky and expensive: they increase the floor on the amount of time operations take, and they rely on 
unpredictable timings to align for success.

Avoid all three; when you see them in existing code in which you are working, refactor the code to avoid them.

## Avoid adding caches

Cache layers cost memory, and usually paper over underlying architectural problems. Before adding a cache, consider
whether the performance improvements can be achieved in some other more principled fashion. Before adding a cache,
quantify the performance improvements that the cache will bring, under different loads and read/write patterns. If
a cache introduces less than a clear 10x performance benefit in normal usage, or introduces a regression in any kind
of usage pattern, then reject it as a performance improvement.

## Push, don't pull

Never poll, never use a timer to trigger work, never trigger work on a periodic interval. Use push (e.g. sending 
notifications on long-lived sockets) instead. ("Work" here does not include UI animations.)

## Data formats, protocols, and storage

Avoid designing formats and protocols with version numbers. Instead, design formats and protocols to be both 
backward and forward compatible.

Byte data must be stored as actual bytes, not base64, never data: URLs, nor any similarly inefficient schemes. 
Byte data should, as much as possible, use zero-copy transfers (e.g. sharing read-only buffers, not copying 
bytes). Byte data should never be transferred over text protocols or in text formats like XML or JSON. It is never 
acceptable to use base64, and hex byte strings are only allowed in debug output (and long values must be truncated 
to keep logs readable).

Formats should avoid encoding data in ways that allow erroneous conditions to be expressed. For example, avoid a
bit field with mutually exclusive bits, avoid specifying the length of a data packet that itself specifies the
length of some internal data, avoid giving a count for repeating data that uses a sentinel to mark the last entry.

Round-tripping data should either succeed without data loss or fail loudly.

In general, prefer the simplest carrier possible. UDP is simpler than TCP, which is simpler than WebSockets, which 
is simpler than Server Sent Events, which is simpler than REST. A bespoke binary protocol is simpler than a 
bespoke text protocol which is simpler than a JSON vocabulary which is simpler than an XML vocabulary.

## Avoid action-at-a-distance

Code should never change the behaviour of other code, e.g. dynamically replacing a method implementation or using 
reflection or monkey-patching APIs. Code should always be self-explanatory: what it appears to do should match 
what it does. Looking at a method's definition should safely tell you what that method does.

## Avoid casts

Code should be type-safe, which, when well architected, removes the needs for casts. If you find yourself reaching 
for casts or cast analogues, type laundering, `is` checks, etc, consider how to refactor the APIs involved to 
avoid the need.

## Avoid code traps

Only ever spread an array into a function call if the array length is known to be bounded to a small length. If 
the array could ever have more than a dozen or so values, pass in the array and have the function work on the 
array instead. Spreading an array with thousands of values can cause a stack overflow.

## Avoid fake security

Prompting the user for permission is not a security model. Users are not qualified to advocate on their behalf. 
Even among experienced users, prompts lead to prompt-fatigue. Attackers can always make dangerous operations seem 
safe to a user. Security cannot rely on the user to verify what operations are safe and which are not.

A prompt is also not a good way to obtain consent or to prevent mistakes. Prompt fatigue means the user is not 
giving meaningful informed consent, nor meaningfully understanding the mistake the prompt would guard against. 
Interrupting the user also puts them in the wrong frame of mind for either. Use other mechanisms, as documented in 
the literature: for example, let the action that expresses the user's choice grant exactly the access it names, 
and offer undo instead of asking for confirmation.

## Private API usage

When writing code for macOS or iOS applications that are intended for app store distribution (e.g. weaver), never 
use private APIs.

You may use private APIs for other efforts, e.g. local tools, tests, work in the "contraptions" repo, etc.

# Writing tests

Tests should verify both the positive and the negative: when verifying that a set of inputs results in a specific 
output, also verify that a different set of inputs does not result in the first test's output.

Tests should check the invariants and behaviors that users care about, rather than implementation details. The 
best tests are those that would survive a correct refactor untouched, and would catch a trivial (but incorrect) 
change.

The CI system tracks the total number of uncovered lines in a repository. This number is expected to always go 
down. Every PR should include tests that decrease the total number of uncovered lines, above and beyond merely 
covering the new and changed code in the PR.

Given the speed at which these repositories are modified, and the minimal review that PRs experience, any code 
that is not tested is guaranteed to bit rot and regress very soon. If our work regresses, then our time writing it 
was wasted. Therefore it is imperative to defensively cover all code.

When writing user interface tests, make sure they do not grab focus, render over active windows, or otherwise 
affect the user's interface. All of those are extremely disruptive to the user.

Tools that set tests apart from other code, such as the T key of `hixide` in contraptions, read the `test` Git 
attribute. In any repository where you add or find a test, test fixture, or test-support file whose path does not 
follow a common test naming convention (a `test/` or `tests/` directory, `x.test.ts`, `x_test.go`, `ExTests.swift`, 
`androidTest/`, and similar), add a line for it to the repository's `.gitattributes`, such as 
`apple/scripts/test-* test`. Prefer a pattern that covers the whole convention over a line for each file. Where a 
file's name looks like a test but the file is not one, mark it with `-test`. Check the result with `git check-attr 
test -- PATH`, which prints `set`, `unset`, or `unspecified`.
