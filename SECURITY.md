# Security policy

## Report a vulnerability privately

Use [GitHub private vulnerability reporting](https://github.com/alchemistklk/hatchra/security/advisories/new).
Include the Hatchra version or commit, macOS and Colima versions, the command
you ran, the expected boundary and the impact you observed. Use a minimal
example with synthetic data. Remove credentials, personal paths and private
project content. Keep vulnerability details out of public issues and pull
requests.

## Trust model for 0.4.0

Use Hatchra for short checks and previews on a trusted Mac. Tasks share a
Linux kernel and Docker daemon inside one Colima VM. A kernel or runtime
compromise could affect other tasks. Avoid hostile code and mutually
untrusted tenants. If you require a separate VM per task, pass
`--require-vm`. This release rejects the request before execution.

### Installation and host permissions

Run the installer from a reviewed checkout as your regular macOS user.
`scripts/link-cli` links directly to that checkout, so future edits can run
with your account's permissions. Protect the checkout, host tools,
`~/.local/share/hatchra` and the Colima profile from untrusted writers.

`scripts/install-colima` uses the network, manages the dedicated Colima
profile and builds the task image. It checks downloaded tool archives
against SHA-256 hashes, uses digest-pinned base images and records the local
engine and image IDs. These checks rely on trusted installation scripts and
local state.

Anyone with access to the Docker socket can control the engine and bypass
task restrictions. Keep the socket and general Docker commands away from
guest code. Review [Compose builds and persistent services](docs/compose.md)
separately, including their build inputs, host mounts and published ports.

### Guest execution

- `exec` and `serve` run as UID 10001 with all Linux capabilities dropped,
  privilege escalation disabled and only loopback networking. Tasks have
  no host directory or Docker socket mounts. The root filesystem defaults
  to read-only. Programs can write and execute files in `/tmp`.
- `--input` enables a disposable writable container layer to copy a snapshot
  into `/work` with read-only permissions. Changes never sync back. Review
  every file you supply. Filename checks cannot detect secrets in contents.
- `--data` runs temporary PostgreSQL and Redis instances inside the same
  container. The command receives their credentials. Avoid printing the
  environment or passing sensitive data through task output.
- `serve` relays TCP traffic through a listener on the Mac's `127.0.0.1`.
  Other local processes can connect. The relay provides no authentication.
  Protect sensitive endpoints in the application and stop previews promptly.
- `once` requires a trusted local image. It rejects declared volumes and
  uses the inspected image ID without verifying provenance. The image's
  default user may be root, and the container layer is writable.
