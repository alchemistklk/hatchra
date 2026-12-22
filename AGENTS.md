# Hatchra

Keep this CLI independent of task schedulers and product repositories.
Use scripts/lint-agent for offline checks. Run the live checks described in
docs/maintenance.md on a supported Mac after changes to runtime behavior.
Keep the CLI argument contract, lease format and exit codes stable.
Never commit host state, archives, credentials, guest disks or live logs.
Keep task containers offline, input snapshots read-only and published TCP listeners
on host loopback. Only terminate resources proven to belong to the test.
