# Maintenance and recovery

These checks cover Hatchra 0.4.0 and its disposable `hatchra` Colima profile.
For persistent workloads, see [Compose and Buildx](compose.md). Run commands
from the checkout root so the CLI and check scripts use the same revision.

## Validate a change

Run the offline checks first. They exercise the CLI help, shell syntax and
unit tests without starting a VM.

```sh
scripts/lint-agent
```

After runtime changes, use an idle Apple Silicon Mac with Hatchra installed.
Check the initial state before starting the engine.

```sh
scripts/hatchra engine status
scripts/hatchra vm-status
```

Wait for `active` to be empty and `queued` to be zero. Reserve the machine for
the test window. The load test expects all five slots and the lifecycle test
deliberately kills its own CLI process.

```sh
scripts/hatchra engine start
scripts/hatchra doctor --data
scripts/check-sandbox-service
scripts/check-sandbox-service --data
scripts/check-colima-lifecycle --data
scripts/check-sandbox-vm --jobs 20
scripts/hatchra gc
scripts/hatchra vm-status
```

Stop at the first failure. Use these results to locate the problem.

- **Doctor** should report `ok: true`. It verifies the host, engine identity
  and installed image ID. The tool and data flags reflect the image check.
  The live checks below exercise the programs inside the image.
- **Service** checks read-only input, an HTTP response containing the expected
  marker, and release of both the loopback listener and the lease.
- **Lifecycle** checks guest restrictions, PostgreSQL and Redis responses,
  protection of an active container during a GC preview, and cleanup after
  the CLI receives `SIGKILL`.
- **Load** checks concurrency, queueing, timeouts and cancellation. The final
  status should show no active or queued tasks. On a clean machine, the GC
  preview should show empty `orphans`, `busy` and `skipped` lists.

### Verify on-demand startup and shutdown

Explicit startup keeps the engine running. To test automatic shutdown, stop
the idle engine and let a short task start it again.

```sh
scripts/hatchra engine stop
scripts/hatchra exec -- node -p '6 * 7'
scripts/hatchra engine status
sleep 130
scripts/hatchra engine status
```

Expect `42`, then `auto_stop: true`, then `running: false`. A local waiter
checks for idle shutdown after 120 seconds. Active or queued work can delay
shutdown. If the engine was intentionally kept warm before the test, restore
that state with `scripts/hatchra engine start`.

## Diagnose a failure

**Doctor exits with status 1.** Check `scripts/hatchra engine status` first.
Neither command starts the engine. If the engine is stopped, start it and
repeat the check. If the engine is verified but the image is missing, follow
the rebuild procedure below.

**Engine identity or profile validation fails.** Preserve
`~/.local/share/hatchra/engine-id` and the original profile under
`~/.colima/hatchra/`. Check the profile configuration, socket and disk against
the original installation. Restore the verified profile before retrying.
Do not rewrite the ID to adopt an unfamiliar engine or relax the mount and
forwarding restrictions.

**A task cannot get a slot.** Inspect `scripts/hatchra vm-status`. Up to 40
requests can wait in FIFO order for up to 30 seconds. Reduce concurrency or
wait for existing tasks to finish. Increasing the guest timeout does not
extend the queue deadline.

**A task was interrupted or the engine refuses to stop.** Allow the supervisor
to clean up, then check the leases and preview collection on the running
engine.

```sh
scripts/hatchra vm-status
scripts/hatchra gc
```

- `busy` means the slot is locked. Leave it alone.
- `skipped` means ownership or state could not be verified. Preserve the
  container and its records for investigation.
- `orphans` lists candidates that passed the slot lock, container identity,
  labels and local run record checks. Review every candidate before applying.

If all candidates belong to abandoned tasks, keep new work paused and run
`scripts/hatchra gc --apply`. This scans again and can remove **all** eligible
orphans at that moment. Check `removed`, then repeat the preview. Collection
does not prune images, volumes or persistent services.

Even a stopped container blocks engine shutdown. If the preview is empty
and shutdown still fails, inspect all containers on the verified task engine.

```sh
docker --config "$HOME/.local/share/hatchra/docker" \
  --host "unix://$HOME/.colima/hatchra/docker.sock" ps --all --no-trunc
```

Resolve ownership with the container owner before retrying shutdown. Never
kill a process based only on a PID from an old lease.

## Interrupted installation

If a partial first launch left a profile or disk without an engine ID,
the installer will refuse to adopt it. Inspect the Colima profile, disk and
their ownership before recovery. Do not copy an ID from another profile
or delete a data disk to bypass the check. The tested engine uses the
containerd image store. Other stores may return a different ID for a pinned
manifest. Keep digest checks enabled and investigate any mismatch.

## Rebuild the task image

Use a trusted host terminal with network access and an idle engine. For an
interrupted first install with a verified engine and no `image-id`, rerun
`scripts/install-colima`. Use the following commands to replace an existing image.

```sh
scripts/install-colima --upgrade
scripts/hatchra doctor --data
```

The installer verifies tool downloads and base image digests, disables
network access for build steps, and tests PostgreSQL, Redis, Node.js, Python,
Go and pnpm. It atomically replaces `~/.local/share/hatchra/image-id` only
after those checks pass. A failure before replacement leaves the previous
pin intact. Keep the previous image until live validation succeeds. If a
rebuild fails, investigate the reported download, digest or smoke test
failure before retrying. Finish with the live checks above.
