"""Verify lease ownership and a cancelled run's persistent lease without remote writes."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


MOCK_GH = """#!/usr/bin/env python3
import os
from pathlib import Path
import sys

args = sys.argv[1:]
prefix = "repos/li-minjian/Traveller/git"
tag = "tags/ci/dev-build-lease"
state = Path(os.environ["LEASE_STATE"])
sha = os.environ["GITHUB_SHA"]
if args == ["api", "-X", "POST", f"{prefix}/refs", "-f", f"ref=refs/{tag}", "-f", f"sha={sha}"]:
    try:
        with state.open("x") as lock:
            lock.write(sha)
    except FileExistsError:
        sys.exit(1)
elif args == ["api", f"{prefix}/ref/{tag}", "--jq", ".object.sha"]:
    print(state.read_text())
elif args == ["api", "-X", "DELETE", f"{prefix}/refs/{tag}"]:
    state.unlink()
else:
    sys.exit(f"Unexpected GitHub request: {args}")
"""


class DevLeaseTest(unittest.TestCase):
    def test_cancelled_release_blocks_other_builds_until_reconciled(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stub = root / "gh"
            stub.write_text(MOCK_GH)
            stub.chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                "GITHUB_REPOSITORY_ID": "1418649544",
                "GITHUB_REPOSITORY": "li-minjian/Traveller",
                "GITHUB_REF": "refs/heads/feature/cloud-run-deployment",
                "GITHUB_REF_PROTECTED": "true",
                "LEASE_STATE": str(root / "state"),
            }

            def lease(operation, sha):
                return subprocess.run(
                    ["bash", Path(__file__).with_name("dev-build-lease.sh"), operation],
                    env={**env, "GITHUB_SHA": sha},
                    capture_output=True, text=True, check=False,
                ).returncode

            first, second = "a" * 40, "b" * 40
            self.assertEqual(lease("acquire", first), 0)
            self.assertNotEqual(lease("acquire", second), 0)
            self.assertNotEqual(lease("release", second), 0)
            self.assertEqual((root / "state").read_text(), first)
            self.assertEqual(lease("release", first), 0)
            self.assertEqual(lease("acquire", second), 0)
            self.assertEqual(lease("release", second), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
