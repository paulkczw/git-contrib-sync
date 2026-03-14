"""
Queue management for git-contrib-sync.
"""
import json
import random
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from .models import CommitInfo


@dataclass
class QueuedCommit:
    """A commit waiting in the queue to be synced."""

    repo_url: str
    repo_hash: str
    commit_hash: str
    commit_datetime: str
    added_at: str

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "QueuedCommit":
        return cls(**data)


class SyncQueue:
    """Manages a persistent queue of commits to sync."""

    def __init__(self, queue_file: Path):
        self.queue_file = queue_file
        self._items: list[QueuedCommit] = []
        self._loaded = False

    def _ensure_loaded(self) -> None:
        """Ensure queue is loaded from disk."""
        if not self._loaded:
            self.load()

    def load(self) -> None:
        """Load queue from file."""
        if self.queue_file.exists():
            data = json.loads(self.queue_file.read_text())
            self._items = [QueuedCommit.from_dict(item) for item in data.get("items", [])]
        else:
            self._items = []
        self._loaded = True

    def save(self) -> None:
        """Save queue to file."""
        self.queue_file.parent.mkdir(parents=True, exist_ok=True)
        data = {"items": [item.to_dict() for item in self._items]}
        self.queue_file.write_text(json.dumps(data, indent=2))

    def add(self, commits: list[tuple[str, CommitInfo]], skip_existing: bool = True) -> int:
        """
        Add commits to the queue.

        Args:
            commits: List of (repo_url, CommitInfo) tuples
            skip_existing: Skip commits already in queue

        Returns:
            Number of commits added
        """
        self._ensure_loaded()

        existing_keys = set()
        if skip_existing:
            existing_keys = {f"{c.repo_hash}:{c.commit_hash}" for c in self._items}

        added = 0
        now = datetime.now().isoformat()

        for repo_url, info in commits:
            key = f"{info.repo_hash}:{info.commit_hash}"
            if key in existing_keys:
                continue

            self._items.append(
                QueuedCommit(
                    repo_url=repo_url,
                    repo_hash=info.repo_hash,
                    commit_hash=info.commit_hash,
                    commit_datetime=info.commit_datetime,
                    added_at=now,
                )
            )
            existing_keys.add(key)
            added += 1

        if added > 0:
            self.save()

        return added

    def pop(self, count: int) -> list[QueuedCommit]:
        """
        Remove and return commits from the queue.

        Commits are taken in chronological order (oldest commit_datetime first).
        """
        self._ensure_loaded()

        if count <= 0 or not self._items:
            return []

        # Sort by commit_datetime to process oldest first
        self._items.sort(key=lambda x: x.commit_datetime)

        popped = self._items[:count]
        self._items = self._items[count:]

        self.save()
        return popped

    def peek(self, count: int) -> list[QueuedCommit]:
        """Preview commits without removing them."""
        self._ensure_loaded()
        sorted_items = sorted(self._items, key=lambda x: x.commit_datetime)
        return sorted_items[:count]

    def size(self) -> int:
        """Get the number of commits in queue."""
        self._ensure_loaded()
        return len(self._items)

    def clear(self) -> int:
        """Clear all commits from queue. Returns number cleared."""
        self._ensure_loaded()
        count = len(self._items)
        self._items = []
        self.save()
        return count

    def get_by_date(self) -> dict[str, int]:
        """Get commit counts grouped by date (from commit_datetime)."""
        self._ensure_loaded()

        by_date: dict[str, int] = {}
        for item in self._items:
            date = item.commit_datetime[:10]  # YYYY-MM-DD
            by_date[date] = by_date.get(date, 0) + 1

        return dict(sorted(by_date.items()))

    def get_by_repo(self) -> dict[str, int]:
        """Get commit counts grouped by repo_hash."""
        self._ensure_loaded()

        by_repo: dict[str, int] = {}
        for item in self._items:
            by_repo[item.repo_hash] = by_repo.get(item.repo_hash, 0) + 1

        return by_repo

    def get_random_batch_size(self, min_size: int, max_size: int) -> int:
        """Get a random batch size within the given range."""
        return random.randint(min_size, max_size)
