"""Historical AWS transport identity checks; not used by active FirstVDS CD."""

import json
import os
import re
import subprocess

from scripts.ssm_proxy import command as ssm_command


def aws_identity() -> None:
    """Reject absent/other AWS credentials before opening an SSM session."""
    role = os.environ["AWS_ROLE_ARN"]
    match = re.fullmatch(
        r"arn:aws:iam::([0-9]{12}):role/skinulis-github-production", role
    )
    session = os.environ["AWS_ROLE_SESSION_NAME"]
    if match is None or re.fullmatch(r"skinulis-gh-[0-9]+-[0-9]+", session) is None:
        raise ValueError("Invalid deployment role")
    ssm_command()  # Validate region/target before any AWS API call.
    result = subprocess.run(
        ["aws", "sts", "get-caller-identity", "--output", "json"],
        capture_output=True,
        timeout=30,
        check=False,
    )
    if result.returncode:
        raise RuntimeError("AWS credentials unavailable")
    identity = json.loads(result.stdout)
    if (
        identity.get("Account") != match[1]
        or identity.get("Arn")
        != f"arn:aws:sts::{match[1]}:assumed-role/skinulis-github-production/{session}"
    ):
        raise ValueError("Unexpected AWS principal")
