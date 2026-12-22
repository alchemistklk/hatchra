"""Create a stopped container from a caller-trusted local image."""
import json
import re
import subprocess


def once(docker, argv, token, slot):
    """The caller owns start, timeout and cleanup by token."""
    if len(argv) < 2 or not argv[0] or argv[0].startswith("-") or not argv[1]:
        raise ValueError("supply a trusted local image and a command")
    if not re.fullmatch("[0-9a-f]{32}", token) or not re.fullmatch("[0-9]+", slot):
        raise ValueError("invalid run token or slot")

    result = subprocess.run(docker + ["image", "inspect", argv[0]], check=True,
                            capture_output=True, text=True, timeout=25)
    records = json.loads(result.stdout)
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], dict):
        raise ValueError("expected one local image")
    image = records[0].get("Id")
    config = records[0].get("Config")
    if not isinstance(image, str) or not re.fullmatch("sha256:[0-9a-f]{64}", image):
        raise ValueError("invalid local image ID")
    if not isinstance(config, dict) or config.get("Volumes") not in (None, {}):
        raise ValueError("image must have a config without VOLUME declarations")

    # Pin the inspected ID. Docker stops parsing options at the image argument.
    args = docker + [
        "create", "--rm", "--pull", "never", "--name", "hatchra-" + token,
        "--label", "io.hatchra.run=" + token, "--label", "io.hatchra.slot=" + slot,
        "--network", "none", "--cpus", "1", "--memory", "512m", "--pids-limit", "256",
        "--log-driver", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--entrypoint=" + argv[1], image, *argv[2:],
    ]
    result = subprocess.run(args, check=True, capture_output=True, text=True, timeout=25)
    cid = result.stdout.strip()
    if not re.fullmatch("[0-9a-f]{64}", cid):
        raise ValueError("invalid Docker container ID")
    return cid
