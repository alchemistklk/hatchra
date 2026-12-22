# Contributing to Hatchra

Keep changes focused and add a regression test for a bug fix. Preserve CLI
arguments, exit codes and the lease format. Keep tasks offline, input snapshots
read-only and published ports bound to host loopback.

## Offline checks

From the repository root with Python 3.11 or later, run the same checks as CI.

```sh
scripts/lint-agent
```

This checks executable permissions, CLI help and shell syntax, then runs the
unit tests. It requires no running Colima profile.

## Live checks for runtime changes

On an idle Apple Silicon Mac, confirm that the CLI points to your checkout and
follow the [maintenance sequence](docs/maintenance.md). It exercises service
readiness, private databases, recovery after interruption and concurrent tasks.
Verify that test ports and leases are released. After the final on-demand run,
wait more than 120 seconds and confirm shutdown with `hatchra engine status`.

Only stop or remove resources you can verify belong to your test. Preview
orphans with `hatchra gc`. Leave unknown containers and persistent services
alone.

## Pull requests

Explain the behavior change and give reviewers a minimal way to reproduce it.
Report offline and live results separately, including any skipped checks and
why. Flag compatibility or isolation changes for review.

Use synthetic fixtures. Check file contents for credentials before passing
them to `--input`. Redact secrets and connection URLs from review evidence.
Keep host state, archives, guest disks and live logs out of commits.
