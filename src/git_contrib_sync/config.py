"""
Configuration management for git-contrib-sync.
"""
import hashlib
import json
import os
import re
from pathlib import Path


def get_default_config_dir() -> Path:
    """Get the default configuration directory."""
    return Path(
        os.environ.get(
            "GIT_CONTRIB_SYNC_CONFIG", Path.home() / ".config" / "git-contrib-sync"
        )
    )


def anonymize_hash(value: str, salt: str) -> str:
    """Hash a value for privacy."""
    salted = f"{salt}:{value}"
    return hashlib.sha256(salted.encode()).hexdigest()[:8]


def get_repo_local_path(repo_url: str, repos_dir: Path) -> Path:
    """Convert repo URL to local path."""
    match = re.search(r"[/@]([^/:]+)[/:](.+?)(?:\.git)?$", repo_url)
    if match:
        host = match.group(1)
        path = match.group(2)
        name = f"{host}_{path}"
        name = re.sub(r'[<>:"/\\|?*@~]', "_", name)
        name = re.sub(r"_+", "_", name)
        return repos_dir / f"{name}.git"
    else:
        return repos_dir / f"{hashlib.md5(repo_url.encode()).hexdigest()}.git"


class Config:
    """Manages application configuration."""

    REQUIRED_FIELDS = ["gh_token", "target_repo", "git_email", "instance_name", "gh_email"]

    def __init__(self, config_dir: Path | None = None):
        self.config_dir = config_dir or get_default_config_dir()
        self.config_file = self.config_dir / "config.json"
        self.state_file = self.config_dir / "state.json"
        self.queue_file = self.config_dir / "queue.json"
        self.repos_dir = self.config_dir / "repos"
        self.target_repo_dir = self.config_dir / "target-repo"
        self._data: dict = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        """Ensure configuration is loaded."""
        if not self._loaded:
            self.load()

    def load(self) -> None:
        """Load configuration from file."""
        if self.config_file.exists():
            self._data = json.loads(self.config_file.read_text())
        else:
            self._data = {"repos": []}
        self._loaded = True

    def save(self) -> None:
        """Save configuration to file."""
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.config_file.write_text(json.dumps(self._data, indent=2))
        self.config_file.chmod(0o600)

    def validate(self) -> list[str]:
        """Validate configuration. Returns list of missing required fields."""
        self._ensure_loaded()
        return [k for k in self.REQUIRED_FIELDS if not self._data.get(k)]

    def is_valid(self) -> bool:
        """Check if configuration is complete."""
        return len(self.validate()) == 0

    # Properties for configuration values

    @property
    def instance_name(self) -> str:
        """Get instance name."""
        self._ensure_loaded()
        return self._data.get("instance_name", "")

    @instance_name.setter
    def instance_name(self, value: str) -> None:
        self._ensure_loaded()
        self._data["instance_name"] = value

    @property
    def git_email(self) -> str:
        """Get git email (used to filter commits)."""
        self._ensure_loaded()
        return self._data.get("git_email", "")

    @git_email.setter
    def git_email(self, value: str) -> None:
        self._ensure_loaded()
        self._data["git_email"] = value

    @property
    def ssh_key(self) -> str | None:
        """Get SSH key path."""
        self._ensure_loaded()
        return self._data.get("ssh_key")

    @ssh_key.setter
    def ssh_key(self, value: str | None) -> None:
        self._ensure_loaded()
        self._data["ssh_key"] = value

    @property
    def gh_email(self) -> str:
        """Get GitHub.com email."""
        self._ensure_loaded()
        return self._data.get("gh_email", "")

    @gh_email.setter
    def gh_email(self, value: str) -> None:
        self._ensure_loaded()
        self._data["gh_email"] = value

    @property
    def gh_token(self) -> str:
        """Get GitHub.com token."""
        self._ensure_loaded()
        return self._data.get("gh_token", "")

    @gh_token.setter
    def gh_token(self, value: str) -> None:
        self._ensure_loaded()
        self._data["gh_token"] = value

    @property
    def target_repo(self) -> str:
        """Get target repo (e.g., username/repo)."""
        self._ensure_loaded()
        return self._data.get("target_repo", "")

    @target_repo.setter
    def target_repo(self, value: str) -> None:
        self._ensure_loaded()
        self._data["target_repo"] = value

    @property
    def repos(self) -> list[str]:
        """Get list of tracked repository URLs."""
        self._ensure_loaded()
        return self._data.get("repos", [])

    def add_repo(self, url: str) -> bool:
        """Add a repository to tracking. Returns True if added, False if already exists."""
        self._ensure_loaded()
        if url in self.repos:
            return False
        self._data.setdefault("repos", []).append(url)
        return True

    def remove_repo(self, url: str) -> bool:
        """Remove a repository from tracking. Returns True if removed, False if not found."""
        self._ensure_loaded()
        if url not in self.repos:
            return False
        self._data["repos"].remove(url)
        return True

    # Helper methods

    def get_repo_hash(self, repo_url: str) -> str:
        """Get anonymized hash for a repo URL."""
        return anonymize_hash(repo_url, self.instance_name)

    def get_commit_hash(self, commit_sha: str) -> str:
        """Get anonymized hash for a commit."""
        return anonymize_hash(commit_sha, self.instance_name)

    def get_repo_local_path(self, repo_url: str) -> Path:
        """Get local path for a repository."""
        return get_repo_local_path(repo_url, self.repos_dir)

    def get_target_repo_url(self) -> str:
        """Get the full target repo URL with token."""
        return f"https://{self.gh_token}@github.com/{self.target_repo}.git"

    # Queue settings

    @property
    def max_commits_per_day(self) -> int:
        """Maximum commits to push per day."""
        self._ensure_loaded()
        return self._data.get("max_commits_per_day", 100)

    @max_commits_per_day.setter
    def max_commits_per_day(self, value: int) -> None:
        self._ensure_loaded()
        self._data["max_commits_per_day"] = value

    @property
    def batch_size_min(self) -> int:
        """Minimum batch size for queue processing."""
        self._ensure_loaded()
        return self._data.get("batch_size_min", 25)

    @batch_size_min.setter
    def batch_size_min(self, value: int) -> None:
        self._ensure_loaded()
        self._data["batch_size_min"] = value

    @property
    def batch_size_max(self) -> int:
        """Maximum batch size for queue processing."""
        self._ensure_loaded()
        return self._data.get("batch_size_max", 35)

    @batch_size_max.setter
    def batch_size_max(self, value: int) -> None:
        self._ensure_loaded()
        self._data["batch_size_max"] = value
