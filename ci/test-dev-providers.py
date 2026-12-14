"""Exercise the Shared DEV provider configuration without cloud writes."""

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
FLIGHT = {
    "FLIGHT_PROVIDER": "flight-service",
    "TRAVELPAYOUTS_TOKEN_SECRET_REF": "traveller-travelpayouts-token:7",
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
elif args[:3] == ["secrets", "versions", "describe"]:
    print(os.environ["MOCK_TOKEN_STATE"])
elif args[:4] == ["run", "services", "describe", "traveller-git"] and "--format=value(status.latestReadyRevisionName)" in args:
    print("traveller-git-00042-test")
elif args[:4] == ["run", "services", "describe", "traveller-git"] and "--format=value(status.latestCreatedRevisionName)" in args:
    print(os.environ.get("MOCK_CREATED_REVISION", "traveller-git-00042-test"))
elif args[:4] == ["run", "services", "describe", "traveller-git"] and "--format=csv[no-heading](status.traffic.tag,status.traffic.revisionName)" in args:
    assert "--flatten=status.traffic[]" in args
    print(",traveller-git-00002-default")
    print("public,traveller-git-00041-old")
    print("shared-dev," + os.environ.get("MOCK_STAGED_REVISION", "traveller-git-00042-test"))
elif args[:4] == ["run", "services", "describe", "traveller-git"] and any(arg.startswith("--filter") for arg in args):
    sys.exit("Unsupported filter on gcloud run services describe")
elif args[:4] == ["run", "services", "describe", "traveller-flight-service"]:
    print(os.environ["MOCK_INVOKER_DISABLED"])
elif args[:4] == ["run", "services", "get-iam-policy", "traveller-flight-service"]:
    print(os.environ["MOCK_FLIGHT_INVOKERS"])
elif args[:4] == ["run", "services", "get-iam-policy", "traveller-places-service"]:
    print(os.environ["MOCK_PLACES_INVOKERS"])
elif args[:4] == ["run", "services", "get-iam-policy", "traveller-mcp-server"]:
    print("serviceAccount:traveller-backend@bpvs-traveler.iam.gserviceaccount.com")
elif args[:4] == ["run", "services", "get-iam-policy", "traveller-journey-planner"]:
    print("serviceAccount:traveller-backend@bpvs-traveler.iam.gserviceaccount.com")
    print("serviceAccount:traveller-mcp@bpvs-traveler.iam.gserviceaccount.com")
elif args[:3] not in (["run", "services", "describe"], ["run", "jobs", "deploy"], ["run", "services", "update-traffic"]) and args[:2] != ["run", "deploy"]:
    sys.exit("Unexpected gcloud call")
'''


class DevProviderTest(unittest.TestCase):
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
                "MOCK_TOKEN_STATE": "ENABLED",
                "MOCK_INVOKER_DISABLED": "",
                "MOCK_FLIGHT_INVOKERS": "serviceAccount:traveller-planner@bpvs-traveler.iam.gserviceaccount.com",
                "MOCK_PLACES_INVOKERS": "serviceAccount:traveller-planner@bpvs-traveler.iam.gserviceaccount.com",
                "PLACES_PROVIDER": "",
                "MCP_ENABLED": "",
                "AGENT_MODE": "",
                "PUBLIC_ACCESS": "",
                "EXTERNAL_PROVIDERS_DISABLED": "",
                **dict.fromkeys(GEMINI, ""),
                **dict.fromkeys(FLIGHT, ""),
                **values,
            }
            result = subprocess.run(["bash", script], cwd=ROOT, env=env, capture_output=True, text=True)
            calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
            return result, calls

    def test_default_is_offline_dummy_without_provider_secrets(self):
        result, calls = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 5)
        self.assertIn("FLIGHT_PROVIDER=dummy", " ".join(calls[2]))
        self.assertIn("LLM_PROVIDER=offline", " ".join(calls[-1]))
        self.assertNotIn("LLM_API_KEY=", str(calls))

    def test_only_django_gets_adc_and_the_bounded_form_profile(self):
        result, calls = self.run_script(**GEMINI)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 5)
        self.assertNotIn("LLM_GEMINI_AUTH=", str(calls[:-1]))
        self.assertNotIn("LLM_API_KEY=", str(calls))
        django = " ".join(calls[-1])
        for binding in ("LLM_PROVIDER=gemini", "LLM_MODEL=gemini-3.8-flash", "LLM_GEMINI_AUTH=adc",
                        "LLM_GEMINI_PROJECT=bpvs-traveler", "LLM_GEMINI_LOCATION=global", "AGENT_MODE=form",
                        "OPTIMIZATION_AGENT_ENABLED=false", "LLM_MAX_ATTEMPTS=1", "LLM_MAX_OUTPUT_TOKENS=4096",
                        "LLM_TIMEOUT_SECONDS=200", "AGENT_TURN_TIMEOUT_SECONDS=260",
                        "AGENT_REQUIRE_PROVIDERS=false", "--timeout=290s"):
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

    def test_only_flight_receives_token_and_is_ready_before_planner(self):
        result, calls = self.run_script(**FLIGHT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[0][:4], ["secrets", "versions", "describe", "7"])
        self.assertIn("--secret=traveller-travelpayouts-token", calls[0])
        migrate, flight, planner, planner_route, django = calls[-5:]
        self.assertEqual(migrate[:4], ["run", "jobs", "deploy", "traveller-migrate"])
        self.assertEqual(flight[:3], ["run", "deploy", "traveller-flight-service"])
        self.assertEqual(planner[:3], ["run", "deploy", "traveller-journey-planner"])
        self.assertEqual(planner_route[:4], ["run", "services", "update-traffic", "traveller-journey-planner"])
        self.assertIn("--to-latest", planner_route)
        self.assertEqual(django[:3], ["run", "deploy", "traveller-git"])
        self.assertIn("--set-secrets=TRAVELPAYOUTS_API_TOKEN=traveller-travelpayouts-token:7", flight)
        self.assertNotIn("TRAVELPAYOUTS_API_TOKEN", str([migrate, planner, django]))
        self.assertIn("FLIGHT_SERVICE_USE_CLOUD_RUN_IAM=true", " ".join(planner))
        self.assertIn("JOURNEY_PLANNER_TIMEOUT_SECONDS=32", " ".join(django))

    def test_unavailable_token_or_public_flight_service_stops_all_deployment(self):
        for overrides in ({"MOCK_TOKEN_STATE": "DISABLED"}, {"MOCK_TOKEN_STATE": ""},
                          {"MOCK_INVOKER_DISABLED": "true"}, {"MOCK_FLIGHT_INVOKERS": "allUsers"}):
            with self.subTest(overrides=overrides):
                result, calls = self.run_script(**FLIGHT, **overrides)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(calls)
                self.assertFalse(any(call[:2] == ["run", "deploy"] or call[:2] == ["run", "jobs"]
                                     for call in calls))

    def test_build_submission_requires_a_pinned_flight_secret_reference(self):
        result, calls = self.run_script("ci/submit-dev-build.sh", **FLIGHT)
        self.assertEqual(result.returncode, 0, result.stderr)
        substitutions = next(arg for arg in calls[0] if arg.startswith("--substitutions="))
        for key, value in FLIGHT.items():
            self.assertIn(f"_{key}={value}", substitutions)

        for ref in ("", "traveller-travelpayouts-token:latest", "other-secret:7"):
            with self.subTest(ref=ref):
                result, calls = self.run_script(
                    "ci/submit-dev-build.sh", **{**FLIGHT, "TRAVELPAYOUTS_TOKEN_SECRET_REF": ref},
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls, [])

    def test_places_is_private_and_ready_before_planner(self):
        result, calls = self.run_script(PLACES_PROVIDER="places-service")
        self.assertEqual(result.returncode, 0, result.stderr)
        places, planner, planner_route, django = calls[-4:]
        self.assertEqual(places[:3], ["run", "deploy", "traveller-places-service"])
        self.assertEqual(planner[:3], ["run", "deploy", "traveller-journey-planner"])
        self.assertIn("PLACES_SOURCE=live", " ".join(places))
        self.assertNotIn("--set-secrets", " ".join(places))
        self.assertIn("PLACES_SERVICE_USE_CLOUD_RUN_IAM=true", " ".join(planner))
        self.assertIn("GEOCODER=photon", " ".join(planner))
        self.assertIn("JOURNEY_PLANNER_TIMEOUT_SECONDS=32", " ".join(django))

        result, calls = self.run_script(PLACES_PROVIDER="places-service", MOCK_PLACES_INVOKERS="allUsers")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any(call[:2] == ["run", "deploy"] or call[:2] == ["run", "jobs"] for call in calls))

    def test_mcp_requires_dependencies_and_is_ready_before_django(self):
        result, calls = self.run_script("ci/submit-dev-build.sh", MCP_ENABLED="true")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, [])

        result, calls = self.run_script(
            **GEMINI, PLACES_PROVIDER="places-service", MCP_ENABLED="true", AGENT_MODE="auto",
            MOCK_PLACES_INVOKERS=("serviceAccount:traveller-planner@bpvs-traveler.iam.gserviceaccount.com\n"
                                  "serviceAccount:traveller-mcp@bpvs-traveler.iam.gserviceaccount.com"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        planner, planner_route, mcp, django = calls[-4:]
        self.assertEqual(planner[:3], ["run", "deploy", "traveller-journey-planner"])
        self.assertEqual(mcp[:3], ["run", "deploy", "traveller-mcp-server"])
        self.assertIn("TOOLS_USE_CLOUD_RUN_IAM=true", " ".join(mcp))
        self.assertIn("AGENT_MODE=auto", " ".join(django))
        self.assertIn("MCP_SERVER_USE_CLOUD_RUN_IAM=true", " ".join(django))
        self.assertIn("AGENT_TOOL_MAX_ROUNDS=0|AGENT_TOOL_MAX_CALLS=0", " ".join(django))
        self.assertIn("AGENT_REQUIRE_PROVIDERS=false", " ".join(django))

    def test_public_profile_advances_the_staged_revision_only(self):
        result, calls = self.run_script(
            **GEMINI, **FLIGHT, PLACES_PROVIDER="places-service", MCP_ENABLED="true",
            AGENT_MODE="auto", PUBLIC_ACCESS="true",
            MOCK_PLACES_INVOKERS=("serviceAccount:traveller-planner@bpvs-traveler.iam.gserviceaccount.com\n"
                                  "serviceAccount:traveller-mcp@bpvs-traveler.iam.gserviceaccount.com"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        django, ready, created, staged, promote = calls[-5:]
        self.assertEqual(django[:3], ["run", "deploy", "traveller-git"])
        self.assertIn("--no-traffic", django)
        self.assertIn("--tag=shared-dev", django)
        self.assertIn("--format=value(status.latestReadyRevisionName)", ready)
        self.assertIn("--format=value(status.latestCreatedRevisionName)", created)
        self.assertIn("--flatten=status.traffic[]", staged)
        self.assertIn("--format=csv[no-heading](status.traffic.tag,status.traffic.revisionName)", staged)
        self.assertEqual(calls[-1][:4], ["run", "services", "update-traffic", "traveller-git"])
        self.assertIn("--update-tags=public=traveller-git-00042-test", calls[-1])
        self.assertFalse(any(arg.startswith("--to-") for arg in calls[-1]))

        # A stale tag must not be promoted, even when the new revision is ready.
        result, calls = self.run_script(
            **GEMINI, **FLIGHT, PLACES_PROVIDER="places-service", MCP_ENABLED="true",
            AGENT_MODE="auto", PUBLIC_ACCESS="true", MOCK_STAGED_REVISION="traveller-git-00041-old",
            MOCK_PLACES_INVOKERS=("serviceAccount:traveller-planner@bpvs-traveler.iam.gserviceaccount.com\n"
                                  "serviceAccount:traveller-mcp@bpvs-traveler.iam.gserviceaccount.com"),
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any(call[:4] == ["run", "services", "update-traffic", "traveller-git"] for call in calls))

    def test_public_profile_rejects_mocks_and_supports_the_kill_switch(self):
        result, calls = self.run_script("ci/submit-dev-build.sh", PUBLIC_ACCESS="true")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, [])

        result, calls = self.run_script(EXTERNAL_PROVIDERS_DISABLED="true")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("EXTERNAL_PROVIDERS_DISABLED=true", " ".join(calls[-1]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
