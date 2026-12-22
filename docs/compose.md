# Compose and Buildx

Run Docker commands from a trusted Mac terminal in the project directory.
Keep the target explicit on every invocation. Leave the default Docker context
unchanged and stop if the selected engine is unavailable. Existing Compose
projects and volumes stay on their original engines.

## Persistent services

Use `hatchra services` only if your Mac already has a compatible Colima
`services` profile. The standard installer sets up the disposable `hatchra`
engine only. Hatchra has no command to provision a persistent VM, migrate
data, or register a new engine ID.

The existing installation must meet these requirements.

- The `colima-services` Docker context in the user's standard Docker configuration
  points to `unix://$HOME/.colima/services/docker.sock` with the home path expanded.
  The daemon name is `colima-services` or `lima-colima-services`. Its independently
  verified ID is the sole value in `~/.local/share/hatchra/services-engine-id`.
- The profile explicitly mounts at least one existing project directory below
  `~/Documents` or `~/.local/share/worktrees`. The roots themselves, hidden
  path components below them, symlinks and paths containing spaces are rejected.
  Limit mounts to the projects that need them.
- The profile uses Docker, SSH port forwarding and IPv4 loopback defaults for
  Docker and bridge port bindings. Automatic context activation, SSH agent
  forwarding, SSH config updates, network addresses and host addresses are
  disabled. Provisioning is null and the environment mapping is empty.
  The [profile validator](../scripts/colima_services.py) accepts a limited
  subset of Colima's generated YAML syntax.

With the Compose plugin available, check the profile and start the VM before
querying the current project.

```sh
(
  set -e
  unset DOCKER_CONFIG DOCKER_CONTEXT DOCKER_HOST
  hatchra services status
  hatchra services start
  docker --context colima-services compose ps
)
```

Without a socket, `status` reports a stopped engine after checking the profile
and ID file. Only `start` checks for the existing VM files and data disk before
booting. With a socket present, Hatchra verifies the context endpoint, daemon
name and ID. If a check fails, verify the original installation with its owner.
Do not replace the pinned ID with one read from an unverified daemon.

Bind published ports explicitly to `127.0.0.1`. For a client that ignores
Docker contexts but supports `DOCKER_HOST`, scope the socket URL to that client.

```sh
host=$(hatchra services socket) && DOCKER_HOST="$host" your-client
```

When all users are finished, `hatchra services stop` shuts down the VM.
It refuses to stop while containers are running. Disposable task cleanup
leaves this engine alone. A volume with no attached container may still hold
persistent data.

## Inspect the disposable engine

The `hatchra` profile has no host directory mounts or automatic port forwarding.
Use files in images or named volumes on this engine. For a temporary loopback
preview, use [`hatchra serve`](../README.md) instead of Compose port publishing.

With the engine running and the Compose and Buildx plugins installed, validate
the Compose file and list builders using Hatchra's private Docker configuration.

```sh
(
  set -e
  unset DOCKER_CONTEXT DOCKER_HOST BUILDX_BUILDER BUILDX_CONFIG
  docker --config "$HOME/.local/share/hatchra/docker" --host "unix://$HOME/.colima/hatchra/docker.sock" compose config --quiet
  docker --config "$HOME/.local/share/hatchra/docker" --host "unix://$HOME/.colima/hatchra/docker.sock" buildx ls
)
```

Keep the same Docker options for further maintenance. Before building, verify
the builder endpoint and review the build context and `.dockerignore`. The CLI
can send local files to the builder even when the VM has no host mounts.

Direct Docker commands bypass Hatchra's task restrictions. Keep the Docker
socket, configuration and CLI on the host. For a disposable check with a
trusted local image, `hatchra once` uses the inspected image ID and rejects
images declaring `VOLUME`. It neither pulls images nor verifies their origin.
