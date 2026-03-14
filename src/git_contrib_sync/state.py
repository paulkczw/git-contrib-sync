"""
Sync state management for git-contrib-sync.
"""
import json
from datetime import datetime, timedelta
from pathlib import Path


class SyncState:
    """Manages sync state persistence."""

    def __init__(self, state_file: Path):
        self.state_file = state_file
        self._data: dict = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        """Ensure state is loaded."""
        if not self._loaded:
            self.load()

    def load(self) -> None:
        """Load state from file."""
        if self.state_file.exists():
            self._data = json.loads(self.state_file.read_text())
        else:
            self._data = {}
        self._loaded = True

    def save(self) -> None:
        """Save state to file."""
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(self._data, indent=2))

    @property
    def last_sync(self) -> datetime | None:
        """Get the last sync datetime."""
        self._ensure_loaded()
        if "last_sync" in self._data:
            return datetime.fromisoformat(self._data["last_sync"])
        return None

    def update_last_sync(self, dt: datetime | None = None) -> None:
        """Update the last sync time."""
        self._ensure_loaded()
        if dt is None:
            dt = datetime.now()
        self._data["last_sync"] = dt.isoformat()
        self.save()

    def reset(self) -> None:
        """Reset all state."""
        self._data = {}
        if self.state_file.exists():
            self.state_file.unlink()
        self._loaded = True

    # Daily push tracking

    def get_today_push_count(self) -> int:
        """Get number of commits pushed today."""
        self._ensure_loaded()
        today = datetime.now().strftime("%Y-%m-%d")
        daily_pushes = self._data.get("daily_pushes", {})
        return daily_pushes.get(today, 0)

    def add_push_count(self, count: int) -> None:
        """Add to today's push count."""
        self._ensure_loaded()
        today = datetime.now().strftime("%Y-%m-%d")

        if "daily_pushes" not in self._data:
            self._data["daily_pushes"] = {}

        current = self._data["daily_pushes"].get(today, 0)
        self._data["daily_pushes"][today] = current + count

        # Clean up old entries (keep last 7 days)
        self._cleanup_old_daily_pushes()
        self.save()

    def _cleanup_old_daily_pushes(self) -> None:
        """Remove daily push entries older than 7 days."""
        if "daily_pushes" not in self._data:
            return

        today = datetime.now()
        cutoff = (today - timedelta(days=7)).strftime("%Y-%m-%d")

        self._data["daily_pushes"] = {
            date: count
            for date, count in self._data["daily_pushes"].items()
            if date >= cutoff
        }

    def get_remaining_today(self, max_per_day: int) -> int:
        """Get remaining commits allowed today."""
        pushed = self.get_today_push_count()
        return max(0, max_per_day - pushed)
