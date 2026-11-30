"""Exercise the release preflight without GitHub, OIDC or Cloud Build access."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SHA = "a" * 40
MOCK_GH = """#!/usr/bin/env python3
import json
import os
import sys

args = sys.argv[1:]
case = os.environ.get("CI_CASE", "success")
sha = os.environ["RELEASE_SHA"]
query = [
    "api", "-X", "GET", "repos/li-minjian/Traveller/actions/workflows/ci.yml/runs",
    "-f", "event=push", "-f", "branch=feature/cloud-run-deployment",
    "-f", f"head_sha={sha}", "-F", "per_page=1",
]
if args == query:
    run = {
        "id": 17, "run_attempt": 2, "head_sha": sha, "event": "push",
        "status": "completed", "conclusion": "success",
    }
    if case in ("failure", "cancelled"):
        run["conclusion"] = case
    if case == "pending":
        run["status"] = "in_progress"
    if case == "other_commit":
        run["head_sha"] = "b" * 40
    print(json.dumps({"workflow_runs": [] if case == "missing" else [run]}))
elif args == ["api", "repos/li-minjian/Traveller/actions/runs/17"]:
    run = {
        "id": 17, "run_attempt": 2, "head_sha": sha, "event": "push",
        "head_branch": "feature/cloud-run-deployment",
        "path": ".github/workflows/ci.yml", "status": "in_progress",
    }
    if case == "wrong_workflow":
        run["path"] = ".github/workflows/other.yml"
    if case == "other_commit":
        run["head_sha"] = "b" * 40
    if case == "old_attempt":
        run["run_attempt"] = 1
    print(json.dumps(run))
elif args == ["api", "--paginate", "repos/li-minjian/Traveller/actions/runs/17/attempts/2/jobs"]:
    gate = {"name": "Quality Gate", "conclusion": "success"}
    if case == "failed_gate":
        gate["conclusion"] = "failure"
    print(json.dumps({"jobs": [] if case == "missing_gate" else [gate]}))
    if case == "duplicate_gate":
        print(json.dumps({"jobs": [gate]}))
else:
    sys.exit(f"Unexpected GitHub request: {args}")
"""


class VerifyDevReleaseTests(unittest.TestCase):
    def run_preflight(self, **overrides):
        with tempfile.TemporaryDirectory() as temp:
            stub = Path(temp, "gh")
            stub.write_text(MOCK_GH)
            stub.chmod(0o755)
            summary = Path(temp, "summary")
            env = {
                **os.environ,
                "PATH": f"{temp}{os.pathsep}{os.environ['PATH']}",
                "GITHUB_REPOSITORY_ID": "1418649544",
                "GITHUB_REPOSITORY": "li-minjian/Traveller",
                "GITHUB_REF": "refs/heads/feature/cloud-run-deployment",
                "GITHUB_REF_PROTECTED": "true",
                "GITHUB_EVENT_NAME": "workflow_dispatch",
                "GITHUB_RUN_ID": "17",
                "GITHUB_RUN_ATTEMPT": "2",
                "GITHUB_SHA": SHA,
                "GITHUB_STEP_SUMMARY": str(summary),
                "RELEASE_SHA": SHA,
                **overrides,
            }
            result = subprocess.run(
                ["bash", Path(__file__).with_name("verify-dev-release.sh")],
                env=env, capture_output=True, text=True, check=False,
            )
            return result, summary.read_text() if summary.exists() else ""

    def test_success_matches_exact_commit_and_attempt(self):
        result, summary = self.run_preflight()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"{SHA} in Actions run 17 (attempt 2)", summary)

    def test_automatic_release_uses_the_current_successful_gate(self):
        result, summary = self.run_preflight(GITHUB_EVENT_NAME="push")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"{SHA} in Actions run 17 (attempt 2)", summary)

    def test_automatic_release_rejects_invalid_context_or_gate(self):
        for case in ("wrong_workflow", "other_commit", "old_attempt", "failed_gate", "missing_gate"):
            with self.subTest(case=case):
                result, summary = self.run_preflight(GITHUB_EVENT_NAME="push", CI_CASE=case)
                self.assertNotEqual(result.returncode, 0, case)
                self.assertEqual(summary, "")

    def test_unauthorized_refs(self):
        for overrides in (
            {"GITHUB_REF": "refs/heads/main"},
            {"GITHUB_REF": "refs/tags/feature/cloud-run-deployment"},
            {"GITHUB_REF_PROTECTED": "false"},
            {"GITHUB_REPOSITORY_ID": "99"},
        ):
            with self.subTest(overrides=overrides):
                result, summary = self.run_preflight(**overrides)
                self.assertIn("requires the protected Traveller deployment branch", result.stderr)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(summary, "")

    def test_invalid_sha(self):
        for sha in ("", "abc", "b" * 40):
            with self.subTest(sha=sha):
                result, summary = self.run_preflight(RELEASE_SHA=sha)
                self.assertIn("Supply the exact full commit SHA", result.stderr)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(summary, "")

    def test_missing_failed_or_ambiguous_ci(self):
        for case in (
            "failure", "cancelled", "pending", "missing", "other_commit",
            "failed_gate", "missing_gate", "duplicate_gate",
        ):
            with self.subTest(case=case):
                result, summary = self.run_preflight(CI_CASE=case)
                self.assertNotEqual(result.returncode, 0, case)
                self.assertEqual(summary, "")


    def test_branch_and_environment_policies_require_technical_checks_only(self):
        root = Path(__file__).parent
        branch = json.loads((root / "branch-protection.json").read_text())
        rules = {rule["type"]: rule.get("parameters") for rule in branch["rules"]}
        self.assertEqual(branch["bypass_actors"], [])
        self.assertEqual(branch["conditions"]["ref_name"]["include"], [
            "refs/heads/main", "refs/heads/feature/cloud-run-deployment",
        ])
        self.assertTrue({"deletion", "non_fast_forward", "required_linear_history"} <= rules.keys())
        self.assertEqual(rules["pull_request"]["required_approving_review_count"], 0)
        self.assertTrue(rules["pull_request"]["required_review_thread_resolution"])
        self.assertTrue(rules["required_status_checks"]["strict_required_status_checks_policy"])
        self.assertEqual(rules["required_status_checks"]["required_status_checks"], [
            {"context": "Quality Gate", "integration_id": 15368},
        ])
        environment = json.loads((root / "shared-dev-environment.json").read_text())
        self.assertEqual(environment["reviewers"], [])
        self.assertEqual(environment["wait_timer"], 0)
        self.assertEqual(environment["deployment_branch_policy"], {
            "protected_branches": False, "custom_branch_policies": True,
        })


if __name__ == "__main__":
    unittest.main(verbosity=2)
