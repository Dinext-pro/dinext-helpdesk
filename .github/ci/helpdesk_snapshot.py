"""Resolve a verified Helpdesk image for an existing HRMS upgrade case."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


IMAGE_REPOSITORY = "ghcr.io/dinext-pro/dinext-helpdesk-ci-bench"
INPUTS = (".github/ci/accept_helpdesk.py", ".github/ci/helpdesk_snapshot.py",
          ".github/ci/constraints.txt", ".github/workflows/dinext-acceptance.yml")


def key(source):
    hashes = {name: hashlib.sha256((source / name).read_bytes()).hexdigest() for name in INPUTS}
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def select(source, version):
    try:
        proof = json.loads(os.environ.get("DINEXT_HELPDESK_CI_IMAGES", ""))
        image = proof[version]
        if proof["key"] != key(source) or not re.fullmatch(re.escape(IMAGE_REPOSITORY) + r"@sha256:[a-f0-9]{64}", image):
            return ""
        if subprocess.run(["docker", "manifest", "inspect", image], capture_output=True, timeout=20).returncode == 0:
            return image
    except (ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired):
        pass
    return ""


if __name__ == "__main__":
    operation, root, *args = sys.argv[1:]
    source = Path(root).resolve()
    if operation == "key":
        print(key(source))
    elif operation == "select":
        print(f"image={select(source, args[0])}")
    else:
        raise SystemExit("Unknown Helpdesk snapshot operation")
