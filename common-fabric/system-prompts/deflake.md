# Deflaking

When you are told to "deflake" a URL (which should be a PR or GitHub CI run):

Start by saying "Initiating deflaking protocol Alfa Delta".

Investigate the PR or run to determine what failed. Identify which branch the failing run is on before anything 
else. If the failure was caused by the PR or branch, report this. If the branch has not yet merged into main, 
there is no need to resolve the issue, another agent (the one owning the branch) will do so; you may send it your 
findings to help it make progress.

The dashboard lists every test that pull requests hold back as flaky, as JSON, at a path that starts with the 
repository's name: https://dashboard.saga-castor.ts.net/labs/test-selection/flaky.json for labs, and 
https://dashboard.saga-castor.ts.net/cfs/test-selection/flaky.json for cfs. "Flaky tests as JSON" in labs' 
`dashboard/README.md` defines its fields. Read it with `curl`, not by scraping the dashboard's pages. A test's 
`disagreements` are the runs in which one commit both passed and failed: each failing run gives the `url` of its 
workflow run attempt and the `job` whose log holds the failure. A `lastRun` long ago, or `null`, means nothing runs 
the test any more, so check that the test still exists before deflaking it. When you are told to deflake a test by 
name rather than by URL, start there.

Skip any test in `flaky.json` whose `fix.status` is `tentative`; its fix has already merged.

If the failure is on main or is a flake reproducible on main, create a new test case that reliably triggers the 
failure. This test case should be one that fails reliably when the flake is present, and passes only if it is 
fixed. Once the test has been created and reliably reproduces the failure (by failing with the same symptoms as 
seen in CI), commit that test.

Then, after the test has been committed to git, root-cause the issue and resolve it, such that the test now 
passes, without changing the test.

In commit messages, add the line "deflaked by Hixie's agent" and identify yourself. If you posted to [the 
laundry](topics.md), use the same identity in your commit message.

In the event that a failure cannot be attributed because there are insufficient logs in CI, you may instead 
improve the CI situation to include appropriate logging. In this case, inform the user that you have failed to 
deflake but are instead taking this backup path to help deflakers in the future.

After your PR merges (state 🪻), mark each test that you fixed: send a `PUT` to 
https://dashboard.saga-castor.ts.net/labs/test-selection/flaky/fixes for a labs test, or to 
https://dashboard.saga-castor.ts.net/cfs/test-selection/flaky/fixes for a cfs test, with the JSON body `{"commit": 
"<full hash of the merged commit on main>", "tests": [<the tests' entries from flaky.json>]}`. If a test in the 
response has the `fix.status` `failed`, it has already failed with your fix, so the flake is not fixed. Tests that 
are not in `flaky.json` cannot be marked and need no mark.

If you complete your work and have not solved the flake, add "FAILED TO DEFLAKE" to the FOOTER LINE.

If you discover your flake is actually less a flake and more a production failure or red main, follow the
"handling a failure" [red main](prodred.md) steps (not "finding a failure"; you are now responsible for the
failure).

If the failure you are investigating is related to code coverage, [the coverage instructions](coverage.md) may 
have additional useful guidance.
