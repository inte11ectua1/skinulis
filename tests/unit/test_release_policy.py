"""No GitHub/registry writes: exercise release trust boundaries with mocked APIs."""

import importlib
import io
import json
import os
import secrets
from email.message import Message
from pathlib import Path
from typing import Any
from urllib.error import HTTPError

import pytest

from scripts import release

SHA = "a" * 40
DIGEST = "sha256:" + "b" * 64


def run_data() -> dict[str, Any]:
    return dict(
        id=99,
        head_sha=SHA,
        head_branch="main",
        head_repository=dict(full_name=release.REPOSITORY),
        event="push",
        path=".github/workflows/ci.yml",
        status="completed",
        conclusion="success",
    )


def environment() -> dict[str, Any]:
    return dict(
        can_admins_bypass=False,
        deployment_branch_policy=dict(
            protected_branches=True, custom_branch_policies=False
        ),
        protection_rules=[
            dict(
                type="required_reviewers",
                prevent_self_review=True,
                reviewers=[dict(type="User", reviewer=dict(login="reviewer"))],
            )
        ],
    )


@pytest.mark.parametrize(
    "value",
    [
        "",
        "main",
        "a" * 39,
        "a" * 41,
        "A" * 40,
        "g" * 40,
        "a" * 40 + "\n",
        "$(touch unsafe)",
    ],
)
def test_full_sha_validation(value: str) -> None:
    with pytest.raises(ValueError):
        release.sha(value)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("head_sha", "c" * 40),
        ("head_branch", "feature"),
        ("event", "pull_request"),
        ("event", "pull_request_target"),
        ("head_repository", {"full_name": "fork/skinulis"}),
        ("path", ".github/workflows/other.yml"),
        ("status", "in_progress"),
        ("conclusion", "failure"),
        ("conclusion", "skipped"),
    ],
)
def test_untrusted_ci_cannot_authorize_release(field: str, value: Any) -> None:
    assert not release.trusted_run(run_data() | {field: value}, SHA)


def test_protected_environment_requires_another_reviewer_and_branch_policy() -> None:
    assert release.protected_environment(environment())
    for field, value in (
        ("protection_rules", []),
        ("deployment_branch_policy", None),
        ("can_admins_bypass", True),
        ("can_admins_bypass", None),
    ):
        assert not release.protected_environment(environment() | {field: value})
    for field, invalid in (("reviewers", []), ("prevent_self_review", False)):
        config = environment()
        config["protection_rules"][0][field] = invalid
        assert not release.protected_environment(config)


@pytest.fixture
def guard_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    event, output = tmp_path / "event.json", tmp_path / "output"
    event.write_text(json.dumps(dict(workflow_run=run_data())))
    for key, value in dict(
        GITHUB_EVENT_PATH=str(event),
        GITHUB_OUTPUT=str(output),
        GITHUB_REPOSITORY=release.REPOSITORY,
        GITHUB_REF="refs/heads/main",
        GITHUB_EVENT_NAME="workflow_run",
        INPUT_SHA=SHA,
        OPERATION="publish",
    ).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(release, "command", lambda *a, **kw: "")
    return output


def api(path: str) -> dict[str, Any]:
    if path.startswith("actions/workflows/"):
        return {"workflow_runs": [run_data()]}
    if "/jobs?" in path:
        return {
            "jobs": [dict(name=name, conclusion="success") for name in release.CHECKS]
        }
    if path == "environments/production":
        return environment()
    return run_data()


@pytest.mark.parametrize("kind", ["workflow_run", "workflow_dispatch"])
def test_guard_proves_exact_ci_and_main_ancestry(
    guard_env: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", kind)
    monkeypatch.setattr(release, "github", api)
    commands: list[list[str]] = []

    def command(args: list[str]) -> str:
        commands.append(args)
        return ""

    monkeypatch.setattr(release, "command", command)
    if kind == "workflow_run":
        # GitHub webhooks do not necessarily include the workflow path.
        data = run_data()
        data.pop("path")
        Path(os.environ["GITHUB_EVENT_PATH"]).write_text(
            json.dumps(dict(workflow_run=data))
        )
    release.guard()
    assert guard_env.read_text() == f"sha={SHA}\nci_run=99\n"
    assert ["git", "merge-base", "--is-ancestor", SHA, "origin/main"] in commands


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("GITHUB_REPOSITORY", "fork/skinulis"),
        ("GITHUB_REF", "refs/heads/feature"),
        ("GITHUB_EVENT_NAME", "pull_request"),
    ],
)
def test_wrong_workflow_context_is_denied(
    guard_env: Path, monkeypatch: pytest.MonkeyPatch, key: str, value: str
) -> None:
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        release.guard()
    assert not guard_env.exists()


@pytest.mark.parametrize("bad", ["ci", "tests", "docker-build"])
def test_missing_or_failed_required_job_blocks_publish(
    guard_env: Path, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    def failing(path: str) -> dict[str, Any]:
        response = api(path)
        if "jobs" in response:
            response["jobs"] = [
                j | {"conclusion": "skipped"} if j["name"] == bad else j
                for j in response["jobs"]
            ]
        return response

    monkeypatch.setattr(release, "github", failing)
    with pytest.raises(ValueError):
        release.guard()


@pytest.mark.parametrize("enabled", [False, True])
def test_deploy_needs_explicit_flag_and_protected_environment(
    guard_env: Path, monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("OPERATION", "deploy")
    monkeypatch.setenv("ROLLOUT_ENABLED", "true" if enabled else "false")
    monkeypatch.setattr(release, "github", api)
    if enabled:
        release.guard()
        assert guard_env.exists()
    else:
        with pytest.raises(ValueError):
            release.guard()


def test_deploy_refuses_unprotected_environment(
    guard_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("OPERATION", "deploy")
    monkeypatch.setenv("ROLLOUT_ENABLED", "true")
    monkeypatch.setattr(
        release,
        "github",
        lambda path: {} if path == "environments/production" else api(path),
    )
    with pytest.raises(ValueError):
        release.guard()


def test_read_only_transport_check_requires_environment_but_not_rollout(
    guard_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("OPERATION", "check-transport")
    monkeypatch.setenv("ROLLOUT_ENABLED", "false")
    monkeypatch.setattr(release, "github", api)
    release.guard()
    assert guard_env.exists()
    monkeypatch.setattr(
        release,
        "github",
        lambda path: {} if path == "environments/production" else api(path),
    )
    with pytest.raises(ValueError):
        release.guard()


def test_untrusted_sha_not_on_main_is_denied_before_deployment(
    guard_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("OPERATION", "deploy")
    monkeypatch.setenv("ROLLOUT_ENABLED", "true")
    monkeypatch.setattr(release, "github", api)

    def command(args: list[str]) -> str:
        if "merge-base" in args:
            raise RuntimeError("Not an ancestor of main")
        return ""

    monkeypatch.setattr(release, "command", command)
    with pytest.raises(RuntimeError):
        release.guard()
    assert not guard_env.exists()


@pytest.mark.parametrize("existing", [True, False])
def test_published_sha_is_never_overwritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    registry = object.__new__(release.Registry)
    replies = iter([DIGEST] if existing else [None, DIGEST])
    monkeypatch.setattr(registry, "digest", lambda value: next(replies))
    monkeypatch.setattr(release, "Registry", lambda: registry)
    commands: list[list[str]] = []

    def command(args: list[str]) -> str:
        commands.append(args)
        if args[1:3] == ["image", "inspect"]:
            return json.dumps(
                [
                    dict(
                        Config=dict(
                            Labels={
                                "org.opencontainers.image.revision": SHA,
                                "org.opencontainers.image.source": "https://github.com/"
                                + release.REPOSITORY,
                            }
                        )
                    )
                ]
            )
        return ""

    monkeypatch.setattr(release, "command", command)
    release.publish(SHA)
    assert output.read_text() == f"image={release.IMAGE}@{DIGEST}\n"
    assert sum(args[1] == "push" for args in commands) == (0 if existing else 1)
    assert sum(args[1] == "build" for args in commands) == (0 if existing else 1)
    assert all(":latest" not in arg for args in commands for arg in args)


@pytest.mark.parametrize(
    ("status", "code"),
    [(401, "UNAUTHORIZED"), (403, "DENIED"), (500, "UNKNOWN"), (404, "OTHER")],
)
def test_registry_errors_are_not_treated_as_absent_tags(
    monkeypatch: pytest.MonkeyPatch, status: int, code: str
) -> None:
    registry = object.__new__(release.Registry)
    registry.token = secrets.token_urlsafe(32)

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise HTTPError(
            "https://ghcr.io/test",
            status,
            "redacted",
            Message(),
            io.BytesIO(json.dumps({"errors": [{"code": code}]}).encode()),
        )

    monkeypatch.setattr(release, "urlopen", fail)
    with pytest.raises(HTTPError):
        registry.digest(SHA)


def test_workflows_keep_pr_secrets_out_and_allow_trusted_auto_deploy() -> None:
    # PyYAML is already locked through pre-commit; no extra dependency is introduced.
    yaml = importlib.import_module("yaml")
    root = Path(__file__).resolve().parents[2]
    ci = yaml.safe_load((root / ".github/workflows/ci.yml").read_text())
    cd = yaml.safe_load((root / ".github/workflows/deploy.yml").read_text())
    assert "pull_request" in ci[True] and "push" in ci[True]
    assert "secrets." not in (root / ".github/workflows/ci.yml").read_text()
    assert not {"pull_request", "pull_request_target"} & cd[True].keys()
    assert cd["permissions"] == {}
    assert cd["concurrency"]["cancel-in-progress"] is False
    assert cd["jobs"]["publish"]["permissions"]["packages"] == "write"
    deploy = cd["jobs"]["deploy"]
    assert deploy["environment"] == "production"
    assert deploy["permissions"] == {
        "contents": "read",
        "actions": "read",
    }
    assert all(
        "id-token" not in cd["jobs"][name]["permissions"]
        for name in ("guard", "publish")
    )
    steps = deploy["steps"]
    recheck = next(
        i
        for i, s in enumerate(steps)
        if s.get("run") == "python3 scripts/release.py guard"
    )
    connection = next(
        i
        for i, s in enumerate(steps)
        if "python3 -m scripts.remote_deploy" in s.get("run", "")
    )
    assert recheck < connection
    assert not any(s.get("uses", "").startswith("aws-actions/") for s in steps)
    assert steps[0]["with"]["ref"] == "${{ github.sha }}"
    assert steps[0]["with"]["path"] == "transport"
    assert any(
        s.get("with", {}).get("path") == "release"
        and s["with"]["ref"] == "${{ needs.guard.outputs.sha }}"
        for s in steps
    )
    assert (
        "workflow_dispatch" in deploy["if"]
        and "workflow_run" in deploy["if"]
        and "PRODUCTION_ROLLOUT_ENABLED" in deploy["if"]
    )
    assert cd[True]["workflow_dispatch"]["inputs"]["enable_polling"]["default"] is False
    for job in cd["jobs"].values():
        for step in job["steps"]:
            if "uses" in step:
                assert len(step["uses"].split("@")[1]) == 40


@pytest.mark.parametrize(
    "case",
    ["valid", "disabled", "stale", "wrong_sha", "manual", "reviewers", "ci_manual"],
)
def test_automatic_rollout_requires_latest_trusted_push(
    guard_env: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    monkeypatch.setenv("OPERATION", "auto-deploy")
    monkeypatch.setenv("ROLLOUT_ENABLED", "false" if case == "disabled" else "true")
    if case == "wrong_sha":
        monkeypatch.setenv("INPUT_SHA", "c" * 40)
    if case == "manual":
        monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")

    def config(path: str) -> dict[str, Any]:
        if path == "environments/production":
            return environment() | {
                "protection_rules": environment()["protection_rules"]
                if case == "reviewers"
                else []
            }
        if case == "ci_manual" and path == "actions/runs/99":
            return run_data() | {"event": "workflow_dispatch"}
        return api(path)

    def command(args: list[str]) -> str:
        if "rev-parse" in args:
            return "c" * 40 if case == "stale" else SHA
        return ""

    monkeypatch.setattr(release, "github", config)
    monkeypatch.setattr(release, "command", command)
    if case == "valid":
        release.guard()
        assert guard_env.exists()
    else:
        with pytest.raises(release.ReleaseRefused) as caught:
            release.guard()
        expected = {
            "disabled": "rollout_disabled",
            "stale": "stale_main",
            "wrong_sha": "sha_mismatch",
            "manual": "auto_source",
            "reviewers": "environment_policy",
            "ci_manual": "auto_source",
        }
        assert caught.value.args == (expected[case],)
        assert not guard_env.exists()


def test_parallel_suites_preserve_required_checks_and_complete_coverage() -> None:
    yaml = importlib.import_module("yaml")
    root = Path(__file__).resolve().parents[2]
    ci = yaml.safe_load((root / ".github/workflows/ci.yml").read_text())
    jobs = ci["jobs"]
    assert release.CHECKS <= jobs.keys()
    assert set(jobs["tests"]["needs"]) == {"unit-tests", "integration-tests"}
    assert jobs["tests"]["if"] == "${{ always() }}"
    assert jobs["ci"]["if"] == "${{ always() }}"
    assert set(jobs["ci"]["needs"]) == {"lint", "types", "tests", "docker-build"}
    commands = {
        name: "\n".join(s.get("run", "") for s in jobs[name]["steps"])
        for name in ("unit-tests", "integration-tests", "tests")
    }
    assert 'pytest -m "not integration"' in commands["unit-tests"]
    assert "pytest -m integration" in commands["integration-tests"]
    assert "coverage run" not in commands["tests"]  # no duplicate test execution
    assert "coverage combine coverage-data" in commands["tests"]
    assert "--fail-under=60" in commands["tests"]
    assert '[[ "$UNIT" == success ]]' in commands["tests"]
    assert '[[ "$INTEGRATION" == success ]]' in commands["tests"]
    assert jobs["integration-tests"]["strategy"]["matrix"]["shard"] == [0, 1, 2]
    assert jobs["integration-tests"]["strategy"]["fail-fast"] is False
    assert "--count 3 --output shard-files.txt" in commands["integration-tests"]
    for index in range(3):
        assert (
            f"test -s coverage-data/.coverage.integration-{index}" in commands["tests"]
        )
    assert "postgres" in jobs["integration-tests"]["services"]
    assert "TEST_DATABASE_URL" in jobs["integration-tests"]["env"]
    for name, suffix in (("unit-tests", "unit"), ("integration-tests", "integration")):
        assert jobs[name]["env"]["COVERAGE_FILE"] == ".coverage." + suffix + (
            "-${{ matrix.shard }}" if suffix == "integration" else ""
        )
        upload = next(
            s
            for s in jobs[name]["steps"]
            if s.get("uses", "").startswith("actions/upload-artifact@")
        )
        assert upload["with"]["include-hidden-files"] is True
        assert upload["with"]["if-no-files-found"] == "error"
    assert not any(j.get("continue-on-error") for j in jobs.values())


def test_auto_deploy_uses_merged_main_ci_without_requesting_pr_or_review_metadata(
    guard_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPERATION", "auto-deploy")
    monkeypatch.setenv("ROLLOUT_ENABLED", "true")
    monkeypatch.setattr(
        release, "command", lambda args: SHA if "rev-parse" in args else ""
    )
    requests: list[str] = []

    def only_ci_and_environment(path: str) -> dict[str, Any]:
        requests.append(path)
        assert path in {
            "actions/runs/99",
            "actions/runs/99/jobs?per_page=100",
            "environments/production",
        }
        return (
            environment() | {"protection_rules": []}
            if path == "environments/production"
            else api(path)
        )

    monkeypatch.setattr(release, "github", only_ci_and_environment)
    release.guard()
    assert guard_env.read_text() == f"sha={SHA}\nci_run=99\n"
    assert len(requests) == 3


@pytest.mark.parametrize(
    "reason",
    [
        "rollout_disabled",
        "stale_main",
        "environment_policy",
        "required_checks",
        "provenance",
    ],
)
def test_release_reports_allowlisted_refusal_reason(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], reason: str
) -> None:
    monkeypatch.setattr("sys.argv", ["release", "guard"])

    def deny() -> None:
        raise release.ReleaseRefused(reason)

    monkeypatch.setattr(release, "guard", deny)
    assert release.main() == 1
    out = capsys.readouterr()
    assert reason in out.out and release.REFUSALS[reason] in out.out
    assert not out.err


@pytest.mark.parametrize("kind", ["unexpected", "unknown_reason", "http"])
def test_release_diagnostics_never_echo_private_exception_data(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    private = secrets.token_urlsafe(48)
    monkeypatch.setattr("sys.argv", ["release", "guard"])

    def fail() -> None:
        if kind == "unknown_reason":
            raise release.ReleaseRefused(private)
        if kind == "http":
            headers = Message()
            headers["Authorization"] = "Bearer " + private
            raise HTTPError(
                "https://example.invalid/" + private,
                403,
                private,
                headers,
                io.BytesIO(private.encode()),
            )
        raise RuntimeError(private)

    monkeypatch.setattr(release, "guard", fail)
    assert release.main() == 1
    output = capsys.readouterr()
    assert private not in output.out + output.err
    assert "Traceback" not in output.out + output.err
    assert (
        "http_error" in output.out
        if kind == "http"
        else "unexpected_error" in output.out
    )
