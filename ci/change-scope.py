"""Skip the stack for verified documentation-only changes in the PR merge tree."""

import subprocess
import sys


paths = subprocess.check_output(
    ["git", "diff", "--name-only", "--no-renames", "-z", sys.argv[1], "HEAD", "--"]
).split(b"\0")[:-1]
docs_only = paths and all(
    path == b"README.md" or (path.startswith(b"docs/") and path.endswith(b".md"))
    for path in paths
)
print("false" if docs_only else "true")
