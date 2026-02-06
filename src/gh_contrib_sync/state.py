"""
Sync state management for gh-contrib-sync.
"""
import json
from datetime import datetime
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
