"""
Data models for git-contrib-sync.
"""
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CommitInfo:
    """Information about a commit to sync."""

    repo_hash: str
    commit_hash: str
    commit_datetime: str


@dataclass
class RepoInfo:
    """Information about a tracked repository."""

    url: str
    local_path: Path
    repo_hash: str

    @property
    def exists(self) -> bool:
        """Check if the local clone exists."""
        return self.local_path.exists()
