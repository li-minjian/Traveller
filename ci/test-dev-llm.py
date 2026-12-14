"""Exercise the Shared DEV ADC configuration without cloud writes."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
GEMINI = {
    "LLM_PROVIDER": "gemini",
    "LLM_MODEL": "gemini-3.8-flash",
}
MOCK_GCLOUD = '''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
with open(os.environ["MOCK_CALLS"], "a") as log:
    print(json.dumps(args), file=log)
if args[:2] == ["builds", "submit"]:
    print(os.environ["BUILD_ID"])
elif args[:2] == ["builds", "describe"]:
    print(json.dumps({
        "source": {"developerConnectConfig": {"revision": os.environ["GITHUB_SHA"],
                   "gitRepositoryLink": os.environ["SOURCE_LINK"]}},
        "substitutions": {"COMMIT_SHA": os.environ["GITHUB_SHA"]},
        "serviceAccount": "projects/bpvs-traveler/serviceAccounts/" + os.environ["EXECUTION_ACCOUNT"],
        "status": "SUCCESS",
    }))
elif args[:3] not in (["run", "services", "describe"], ["run", "jobs", "deploy"]) and args[:2] != ["run", "deploy"]:
    sys.exit("Unexpected gcloud call")
'''


class DevLlmTest(unittest.TestCase):
    def run_script(self, script="deploy/cloud-run-dev.sh", **values):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            log = temp / "gcloud-calls"
            mocks = {
                "gcloud": MOCK_GCLOUD,
                "git": '#!/usr/bin/env bash\nif [[ "$1" == rev-parse ]]; then printf "%s\\n" "$GITHUB_SHA"; fi\n',
            }
            for name, body in mocks.items():
                file = temp / name
                file.write_text(body)
                file.chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{temp}{os.pathsep}{os.environ['PATH']}",
                "MOCK_CALLS": str(log),
                "DEPLOY_DEV": "true",
                "PROJECT_ID": "bpvs-traveler",
                "PROJECT_NUMBER": "95404614849",
                "REGION": "europe-west1",
                "ARTIFACT_REPO": "cloud-run-source-deploy",
                "BUILD_ID": "00000000-0000-4000-8000-000000000001",
                "COMMIT_SHA": "a" * 40,
                "GITHUB_SHA": "a" * 40,
                "GITHUB_STEP_SUMMARY": str(temp / "summary"),
                "SOURCE_LINK": "projects/bpvs-traveler/locations/europe-west1/connections/test/gitRepositoryLinks/test",
                "EXECUTION_ACCOUNT": "traveller-ci@bpvs-traveler.iam.gserviceaccount.com",
                "DB_HOST": "test-pooler.neon.tech",
                "MIGRATION_DB_HOST": "test.neon.tech",
                "DB_USER": "traveller",
                "DB_NAME": "traveller",
                "BACKEND_HOST": "app.run.app",
                "DB_PASSWORD_VERSION": "1",
                "BACKEND_KEY_VERSION": "1",
                "PLANNER_KEY_VERSION": "1",
                **dict.fromkeys(GEMINI, ""),
                **values,
            }
            result = subprocess.run(["bash", script], cwd=ROOT, env=env, capture_output=True, text=True)
            calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
            return result, calls

    def test_default_is_offline_dummy_without_provider_secrets(self):
        result, calls = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 4)
        self.assertIn("FLIGHT_PROVIDER=dummy", " ".join(calls[2]))
        self.assertIn("LLM_PROVIDER=offline", " ".join(calls[-1]))
        self.assertNotIn("LLM_API_KEY=", str(calls))

    def test_only_django_gets_adc_and_the_bounded_form_profile(self):
        result, calls = self.run_script(**GEMINI)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 4)
        self.assertNotIn("LLM_GEMINI_AUTH=", str(calls[:-1]))
        self.assertNotIn("LLM_API_KEY=", str(calls))
        django = " ".join(calls[-1])
        for binding in ("LLM_PROVIDER=gemini", "LLM_MODEL=gemini-3.8-flash", "LLM_GEMINI_AUTH=adc",
                        "LLM_GEMINI_PROJECT=bpvs-traveler", "LLM_GEMINI_LOCATION=global", "AGENT_MODE=form",
                        "OPTIMIZATION_AGENT_ENABLED=false", "LLM_MAX_ATTEMPTS=1", "LLM_MAX_OUTPUT_TOKENS=4096",
                        "LLM_TIMEOUT_SECONDS=18"):
            self.assertIn(binding, django)

    def test_invalid_profiles_are_rejected_before_cloud_build_submission(self):
        for overrides in ({"LLM_PROVIDER": "unknown"}, {"LLM_PROVIDER": "offline"}, {"LLM_MODEL": ""},
                          {"LLM_MODEL": "gemini-model|_DEPLOY_DEV=false"}):
            with self.subTest(overrides=overrides):
                result, calls = self.run_script("ci/submit-dev-build.sh", **{**GEMINI, **overrides})
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls, [])

    def test_cloud_build_receives_the_checked_profile_without_key_references(self):
        result, calls = self.run_script("ci/submit-dev-build.sh", **GEMINI)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[0][:2], ["builds", "submit"])
        substitutions = next(arg for arg in calls[0] if arg.startswith("--substitutions="))
        for key, value in GEMINI.items():
            self.assertIn(f"_{key}={value}", substitutions)
        self.assertNotIn("LLM_API_KEY", substitutions)


if __name__ == "__main__":
    unittest.main(verbosity=2)
