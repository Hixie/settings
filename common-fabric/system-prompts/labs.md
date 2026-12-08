# Labs repositories

## The labs repo is a fork

The labs repository is a fork; `git remote -v` will say this in labs worktrees:

```
origin	git@github.com:Hixie/commontoolsinc.labs.git (fetch)
origin	git@github.com:Hixie/commontoolsinc.labs.git (push)
upstream	git@github.com:commonfabric/labs.git (fetch)
upstream	git@github.com:commonfabric/labs.git (push)
```

## Fetching, rebasing

When you need to see if a labs repository is up to date, use `git fetch upstream`, not just `git fetch`, because 
the fork (`origin`) is very likely out of date (especially its `main` branch); the `origin/main` branch is stale 
and irrelevant; use `upstream/main` as the source of truth.


## Pushing

In the labs repo, your branches and every PR head live in the fork, which is the `origin` remote. The `upstream` 
remote is `commonfabric/labs` and is read-only for you: never push a branch there. Always name both the remote and 
the branch — a bare `git push` follows the branch's tracking ref, which points at `upstream/main` because that is 
where you branched from.


## Start/stop local dev servers with offset

When working in a labs worktree, start and stop the local Common Fabric dev servers with a port offset (expressed 
as a decimal number) strictly equal to the worktree code XX interpreted as a base36 number. For example, labs 4 
uses `--port-offset 4`; labs G uses `--port-offset 16`; labs R2 uses `--port-offset 974`:

  `./scripts/start-local-dev.sh --port-offset N`
  `./scripts/stop-local-dev.sh --port-offset N`

`restart-local-dev.sh` and `check-local-dev.sh` accept the same flag.

The offset shifts the shell/toolshed/inspector ports off their shared base so the running copies don't collide on 
the same ports.


## Relationship to cfs

The checkouts matching `~/dev/commonfabric/cfs/*/vendor/labs/` are separate vendored copies of the labs repo for
use by the Common Fabric Service (cfs repo). When working on the labs repo (`~/dev/commonfabric/labs/XX`), do NOT
edit, sync, or touch files under any `cfs/vendor/labs/` directory — even if they mirror a file being changed. It
is a separate consumer's vendored snapshot, not a mirror to keep in sync.


## Dashboard

Updating (rolling) the deployed [dashboard](https://dashboard.saga-castor.ts.net/) is done through the [infra](infra.md) 
repository.


## CI

### Tests

CI in this repository only runs about 2% of the tests. Run relevant tests locally before relying on CI.

### Data

When possible, answer questions about CI history in this repo from the public test-record store (labs 
`docs/development/test-records.md`, “Reading the data”), which costs no GitHub requests.
