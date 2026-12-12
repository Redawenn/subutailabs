"""Server1 package."""

from pathlib import Path
import sys


def _ensure_repo_root_on_path() -> None:
    # Allow imports like `services.shared_contracts` when launched from `Server1/`.
    repo_root = Path(__file__).resolve().parents[2]
    repo_root_str = str(repo_root)
    if repo_root_str not in sys.path:
        sys.path.insert(0, repo_root_str)


_ensure_repo_root_on_path()
