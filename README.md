# Hatchra

Run offline Linux ARM64 checks and local previews on an Apple Silicon Mac.
Hatchra gives each task a disposable container and reuses one Colima VM
across tasks. The bundled image includes Node.js, pnpm, Python and Go.

[![Checks](https://github.com/alchemistklk/hatchra/actions/workflows/checks.yml/badge.svg)](https://github.com/alchemistklk/hatchra/actions/workflows/checks.yml)

## Install

Use a native arm64 macOS terminal with virtualization support, Git, Python
3.11 or newer on your PATH and Homebrew at `/opt/homebrew`. Setup needs
internet access to download Colima assets, base images and tools.
The tested setup uses Colima 0.10.3 and Docker's containerd image store.
Other stores may fail the installer's image ID checks.

```sh
brew install python colima docker docker-compose docker-buildx
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Python 3.11+ required")'
git clone https://github.com/alchemistklk/hatchra.git
cd hatchra
scripts/install-colima
scripts/link-cli
export PATH="$HOME/.local/bin:$PATH"
hatchra doctor --data
hatchra engine stop
```

The PATH change applies to this shell. For future terminals, add the same
export to your shell profile (for example, `~/.zshrc` for interactive zsh).

Keep the checkout in place. The CLI in `~/.local/bin` links to it.
The installer creates a dedicated `hatchra` profile with 4 CPUs, 4 GiB of
memory and a 24 GiB disk limit. It leaves your Docker context unchanged.
The 0.4.0 CLI still uses the `hatchra/agent:0.3.0` image build and records its
verified local image ID separately.

Installation leaves the engine running. The final `engine stop` puts it
in **on-demand mode**. The next task starts the VM, and Hatchra shuts it
down after two idle minutes. Use `hatchra engine start` to keep it running
until you stop it. Both `hatchra engine status` and `hatchra doctor --data`
leave a stopped VM asleep. The latter exits with status 1 in that case.

## Run a check

```sh
hatchra exec -- node -p 'process.platform + " " + process.arch'
# linux arm64

hatchra exec --data -- sh -ec 'psql -XAtqc "select 1" && redis-cli ping'
# 1
# PONG
```

Use `--data` with `exec` or `serve` for a fresh PostgreSQL 16 database and
Redis 7 instance. The command receives `DATABASE_URL` and `REDIS_URL`.
Both stores disappear when the task ends.

## Preview local files

From the checkout under your home directory, serve a snapshot of the docs.

```sh
hatchra serve --port 8080 --input ./docs -- \
  python3 -m http.server 8080 --bind 127.0.0.1 --directory /work
```

Open the printed `127.0.0.1` address once the server is ready. Hatchra
chooses a free Mac port and forwards it to guest port 8080. To specify both
ports, use `--port 9000:8080`. Press Ctrl-C to stop the preview.

The default timeout is 90 seconds for `exec` and 300 seconds for `serve`.
Set `--timeout` to 1–600 seconds before the `--` separator.

## Isolation

- Tasks share the VM's Linux kernel. Use Hatchra for trusted checks.
  If you need a dedicated VM per task, `--require-vm` fails explicitly.
- Each `exec` or `serve` task runs as a non-root user with 1 CPU, 512 MiB
  of memory and a limit of 256 processes. It has its own loopback interface,
  no external network, no host mounts and no Docker socket.
- By default the root filesystem is read-only. Use `/tmp` for scratch files.
  With `--input`, Hatchra copies read-only files into `/work` on a disposable
  writable layer. Changes never sync back to the Mac.
- Choose a directory below the current working directory under your home
  directory. Inputs can contain up to 4,096 entries and 64 MiB. Exclude
  links and secrets. Filename checks cannot detect credentials in file contents.

## Persistent services

`hatchra services` manages a separate, **pre-existing** `colima-services`
profile. The quickstart does not create it, and the task engine's idle
shutdown leaves it running. See [Compose and Buildx](docs/compose.md)
for prerequisites and usage.

## Further reading

- [Using Hatchra with coding agents](docs/agents.md)
- [Maintenance and upgrades](docs/maintenance.md)
- [Security and reporting](SECURITY.md)
- [Runtime benchmarks](benchmarks/README.md)
- [Contributing](CONTRIBUTING.md)

## License

Hatchra is licensed under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE)
for third-party information.
