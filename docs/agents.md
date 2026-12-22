# Use Hatchra from an agent

After [installing Hatchra](../README.md), add `~/.local/bin` to the `PATH` of the
process that launches the agent. Background workers may have a different
environment from your terminal. Run these checks from the worker itself.

```sh
command -v hatchra
hatchra --version
hatchra engine status
```

## Suggested agent instructions

Copy this block into your agent's instructions. The agent must invoke Hatchra
explicitly. Existing shell and Docker commands keep their usual behavior.

> Use `hatchra exec -- COMMAND` for disposable offline Linux checks. Tasks run
> as a non-root user in containers sharing a Colima VM. If a task requires a
> dedicated VM, pass `--require-vm` and report the error. Hatchra currently
> supports container isolation only. Keep the requested access limits and
> never retry a failed task directly on the host without authorization.
>
> Use `--input` for a small, dedicated fixture directory and `--data` for fresh
> PostgreSQL and Redis instances. For a short preview, use
> `hatchra serve --port GUEST -- COMMAND`. Verify the response, stop your
> preview and confirm cleanup. Follow the project's own procedures for
> long-running services and persistent data.

## Example tasks

Pass an argument array when launching Hatchra programmatically. Put the guest
command and its arguments after `--`. Keep secrets out of command arguments.

```sh
# Check a JSON fixture in a read-only snapshot of ./fixtures.
hatchra exec --input fixtures -- python3 -m json.tool /work/example.json

# Query both disposable databases in a single task.
hatchra exec --data -- sh -c 'psql -XAtqc "select 1" && redis-cli ping'

# Serve a static preview from ./preview for up to two minutes.
hatchra serve --input preview --port 8080 --timeout 120 -- \
  python3 -m http.server 8080 --bind 127.0.0.1 --directory /work
```

The file examples assume a checkout under your home directory with the
indicated subdirectories. Include only files the task needs. For the preview,
put a unique value for this run in `preview/marker.txt` before starting.

## Verify a preview and clean up

1. Launch `hatchra serve` directly and retain the child process handle.
   Passing only the guest port lets Hatchra choose a host port.
2. While the child is running, poll `hatchra vm-status` with a deadline.
   In the JSON `active` array, split each `lease` string on whitespace.
   Match the entire `pid=N` field against the child's PID, then read
   `port=HOST:8080` from that lease.
3. Request `http://127.0.0.1:HOST/marker.txt` using the selected host port.
   Require HTTP 200 and the exact marker. A lease records a reserved slot.
   Another process could still claim the port before the listener starts.
4. Even if verification fails, terminate your child if still running and
   wait for it to exit. Check that its lease has disappeared and the port
   refuses connections. Report unexpected listeners. Never kill a process
   based on a saved PID or port alone.

See the [service check](../scripts/check-sandbox-service) for a Python
implementation. Hatchra uses file locks to identify active slots and queue
entries. Leftover files alone do not indicate running tasks. If set,
`CODEX_THREAD_ID` must be a lowercase UUID and identifies the lease owner.
Otherwise the owner is `manual`.

## Optional host adapter

The examples above use built-in commands. Use `hatchra engine status` for the
task engine and `hatchra vm-status` for occupied slots.

Only `list`, `review`, `deps`, `plan`, `run`, `up`, `stop` and bare `status`
delegate to a separate compatibility adapter. Without one, these commands
fail with `no compatibility adapter installed`.

The adapter runs **on the host** and inherits the caller's environment.
Only the machine owner should install it, by linking
`~/.local/share/hatchra/compat` to a trusted executable supplied by the
project. The `compatibility` field in `hatchra doctor` reports whether Hatchra
can invoke the adapter. Review its behavior and permissions before use.
