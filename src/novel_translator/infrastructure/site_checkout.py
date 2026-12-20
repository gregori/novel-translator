"""Read-only facts about a local novels-site checkout."""

import subprocess
from pathlib import Path


def site_commit(root: Path) -> str | None:
    """Return the checkout HEAD commit, or None outside a git checkout."""
    result = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else None
