"""Trusted-main release policy and write-once SHA publication. Stdlib only."""

import argparse
import base64
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, cast
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPOSITORY = "inte11ectua1/skinulis"
IMAGE = "ghcr.io/" + REPOSITORY
CHECKS = {"lint", "types", "tests", "docker-build", "ci"}


# Only these static messages may reach logs; never format exception/HTTP bodies.
REFUSALS = {
    "invalid_sha": "Use a full 40-character lowercase commit SHA.",
    "command_failed": "Git/Docker command failed; check network, ancestry or registry access. Raw output withheld.",
    "workflow_context": "Release requires the canonical repository and main workflow.",
    "untrusted_source": "Source CI is not a successful trusted main run.",
    "missing_ci": "No successful trusted main CI exists for the selected SHA.",
    "unsupported_event": "Only workflow_run and workflow_dispatch can authorize Release.",
    "sha_not_main": "Selected SHA could not be verified as an ancestor of origin/main.",
    "required_checks": "Trusted CI or required jobs lint/types/tests/docker-build/ci did not all succeed.",
    "auto_source": "Automatic deployment requires a workflow_run from push-main CI.",
    "rollout_disabled": "Deployment is disabled; PRODUCTION_ROLLOUT_ENABLED must be true.",
    "sha_mismatch": "Deployment input SHA does not match the trusted source CI SHA.",
    "stale_main": "Source CI SHA is no longer the latest origin/main; wait for its CI.",
    "environment_policy": "Production Environment policy is incompatible; verify protected branches and disabled admin bypass/extra deployment gates.",
    "manual_event": "Manual deployment/transport checks require workflow_dispatch.",
    "invalid_digest": "Registry returned an invalid immutable image digest.",
    "missing_manifest": "The published image manifest is missing from GHCR.",
    "provenance": "Image OCI source or revision does not match the selected release.",
    "unexpected_error": "Release could not complete; verify configuration and API/network availability. Private details withheld.",
}


class ReleaseRefused(ValueError):
    """An allowlisted reason code, not a credential-bearing exception message."""


def sha(value: str) -> str:
    if re.fullmatch(r"[0-9a-f]{40}", value) is None:
        raise ReleaseRefused("invalid_sha")
    return value


def command(args: list[str], *, data: str | None = None) -> str:
    result = subprocess.run(
        args, input=data, text=True, capture_output=True, timeout=900, check=False
    )
    if result.returncode:
        # Docker/SSH/HTTP diagnostics may include credentials. Never print them.
        raise ReleaseRefused("command_failed")
    return result.stdout.strip()


def github(path: str) -> dict[str, Any]:
    request = Request(
        f"https://api.github.com/repos/{REPOSITORY}/{path}",
        headers={
            "Authorization": "Bearer " + os.environ["GH_TOKEN"],
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urlopen(request, timeout=30) as response:
        return cast(dict[str, Any], json.load(response))


def trusted_run(run: dict[str, Any], target: str) -> bool:
    return (
        run.get("head_sha") == target
        and run.get("head_branch") == "main"
        and run.get("head_repository", {}).get("full_name") == REPOSITORY
        and run.get("event") in {"push", "workflow_dispatch"}
        and run.get("path") == ".github/workflows/ci.yml"
        and run.get("status") == "completed"
        and run.get("conclusion") == "success"
    )


def protected_environment(value: dict[str, Any]) -> bool:
    policy = value.get("deployment_branch_policy") or {}
    return (
        value.get("can_admins_bypass") is False
        and policy.get("protected_branches") is True
        and policy.get("custom_branch_policies") is False
        and any(
            rule.get("type") == "required_reviewers"
            and rule.get("prevent_self_review") is True
            and bool(rule.get("reviewers"))
            for rule in value.get("protection_rules", [])
        )
    )


def automatic_environment(value: dict[str, Any]) -> bool:
    """Require protected branches and no extra human deployment gate."""
    policy = value.get("deployment_branch_policy") or {}
    return (
        value.get("can_admins_bypass") is False
        and policy.get("protected_branches") is True
        and policy.get("custom_branch_policies") is False
        and isinstance(value.get("protection_rules"), list)
        and all(
            rule.get("type") == "branch_policy" for rule in value["protection_rules"]
        )
    )


def guard() -> None:
    if (
        os.environ["GITHUB_REPOSITORY"] != REPOSITORY
        or os.environ["GITHUB_REF"] != "refs/heads/main"
    ):
        raise ReleaseRefused("workflow_context")
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    kind = os.environ["GITHUB_EVENT_NAME"]
    if kind == "workflow_run":
        run = event["workflow_run"]
        target = sha(run["head_sha"])
        # The webhook may omit path; the authoritative API object is checked below.
        if not trusted_run(run | {"path": ".github/workflows/ci.yml"}, target):
            raise ReleaseRefused("untrusted_source")
        run_id = int(run["id"])
    elif kind == "workflow_dispatch":
        target = sha(os.environ["INPUT_SHA"])
        runs = github(f"actions/workflows/ci.yml/runs?head_sha={target}&per_page=100")
        successful = [r for r in runs["workflow_runs"] if trusted_run(r, target)]
        if not successful:
            raise ReleaseRefused("missing_ci")
        run_id = int(successful[0]["id"])
    else:
        raise ReleaseRefused("unsupported_event")
    command(["git", "fetch", "--no-tags", "origin", "main"])
    try:
        command(["git", "merge-base", "--is-ancestor", target, "origin/main"])
    except ReleaseRefused:
        raise ReleaseRefused("sha_not_main") from None
    run = github(f"actions/runs/{run_id}")
    jobs = github(f"actions/runs/{run_id}/jobs?per_page=100")["jobs"]
    if not trusted_run(run, target) or not CHECKS <= {
        j["name"] for j in jobs if j["conclusion"] == "success"
    }:
        raise ReleaseRefused("required_checks")
    operation = os.environ.get("OPERATION")
    enabled = os.environ.get("ROLLOUT_ENABLED") == "true"
    if operation == "auto-deploy":
        if kind != "workflow_run" or run.get("event") != "push":
            raise ReleaseRefused("auto_source")
        if not enabled:
            raise ReleaseRefused("rollout_disabled")
        if os.environ.get("INPUT_SHA") != target:
            raise ReleaseRefused("sha_mismatch")
        if command(["git", "rev-parse", "origin/main"]) != target:
            raise ReleaseRefused("stale_main")
        if not automatic_environment(github("environments/production")):
            raise ReleaseRefused("environment_policy")
    elif operation in {"deploy", "check-transport"}:
        if kind != "workflow_dispatch":
            raise ReleaseRefused("manual_event")
        if operation == "deploy" and not enabled:
            raise ReleaseRefused("rollout_disabled")
        policy = github("environments/production")
        if not (protected_environment(policy) or automatic_environment(policy)):
            raise ReleaseRefused("environment_policy")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        output.write(f"sha={target}\nci_run={run_id}\n")


class Registry:
    def __init__(self) -> None:
        credentials = base64.b64encode(
            (os.environ["GITHUB_ACTOR"] + ":" + os.environ["GH_TOKEN"]).encode()
        ).decode()
        request = Request(
            f"https://ghcr.io/token?service=ghcr.io&scope=repository:{REPOSITORY}:pull,push",
            headers={"Authorization": "Basic " + credentials},
        )
        with urlopen(request, timeout=30) as response:
            self.token = json.load(response)["token"]

    def digest(self, target: str) -> str | None:
        request = Request(
            f"https://ghcr.io/v2/{REPOSITORY}/manifests/{sha(target)}",
            headers={
                "Authorization": "Bearer " + self.token,
                "Accept": "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.index.v1+json",
            },
        )
        try:
            with urlopen(request, timeout=30) as response:
                value = str(response.headers.get("Docker-Content-Digest", ""))
        except HTTPError as error:
            # Only explicit MANIFEST_UNKNOWN means absent. Auth/network errors fail closed.
            if error.code == 404 and any(
                e.get("code") in {"MANIFEST_UNKNOWN", "NAME_UNKNOWN"}
                for e in json.load(error).get("errors", [])
            ):
                return None
            raise
        if re.fullmatch(r"sha256:[0-9a-f]{64}", value) is None:
            raise ReleaseRefused("invalid_digest")
        return value


def publish(target: str) -> None:
    target = sha(target)
    registry = Registry()
    existing = registry.digest(target)
    if existing is None:
        command(
            [
                "docker",
                "build",
                "--pull",
                "--build-arg",
                f"APP_COMMIT_SHA={target}",
                "--tag",
                f"{IMAGE}:{target}",
                ".",
            ]
        )
        command(["docker", "push", f"{IMAGE}:{target}"])
        # A registry bearer may expire during a cold build; request a fresh one.
        existing = Registry().digest(target)
    if existing is None:
        raise ReleaseRefused("missing_manifest")
    pinned = f"{IMAGE}@{existing}"
    command(["docker", "pull", pinned])
    labels = json.loads(command(["docker", "image", "inspect", pinned]))[0]["Config"][
        "Labels"
    ]
    if (
        labels.get("org.opencontainers.image.revision") != target
        or labels.get("org.opencontainers.image.source")
        != f"https://github.com/{REPOSITORY}"
    ):
        raise ReleaseRefused("provenance")
    # Existing SHA tags are never overwritten, including on workflow re-run.
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        output.write(f"image={pinned}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["guard", "publish"])
    parser.add_argument("--sha", default="")
    args = parser.parse_args()
    try:
        if args.operation == "guard":
            guard()
        else:
            publish(args.sha)
    except ReleaseRefused as error:
        reason = error.args[0] if error.args else None
        code = (
            reason
            if isinstance(reason, str) and reason in REFUSALS
            else "unexpected_error"
        )
        print(f"Release refused [{code}] during {args.operation}: {REFUSALS[code]}")
        return 1
    except HTTPError as error:
        status = (
            error.code
            if isinstance(error.code, int) and 100 <= error.code <= 599
            else "unknown"
        )
        print(
            f"Release failed [http_error] during {args.operation}: GitHub/GHCR HTTP status {status}; verify API permissions and registry access. Private details withheld."
        )
        return 1
    except Exception:
        print(
            f"Release failed [unexpected_error] during {args.operation}: {REFUSALS['unexpected_error']}"
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
