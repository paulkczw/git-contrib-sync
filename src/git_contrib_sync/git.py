"""
Git operations for git-contrib-sync.
"""
import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from .models import CommitInfo

if TYPE_CHECKING:
    from .config import Config


class GitOperations:
    """Handles all git-related operations."""

    def __init__(self, config: "Config"):
        self.config = config

    def get_git_env(self) -> dict:
        """Get environment with SSH key configured if set."""
        env = os.environ.copy()

        if self.config.ssh_key:
            ssh_key_path = Path(self.config.ssh_key).expanduser()
            env["GIT_SSH_COMMAND"] = f'ssh -i "{ssh_key_path}" -o IdentitiesOnly=yes'

        return env

    def clone_or_pull(self, repo_url: str, repo_path: Path) -> tuple[bool, str]:
        """Clone repo if not exists, otherwise fetch updates."""
        if repo_path.exists():
            result = subprocess.run(
                ["git", "fetch", "origin", "+refs/heads/*:refs/heads/*", "--prune"],
                cwd=repo_path,
                capture_output=True,
                text=True,
                env=self.get_git_env(),
            )
            return result.returncode == 0, result.stderr
        else:
            repo_path.parent.mkdir(parents=True, exist_ok=True)
            result = subprocess.run(
                ["git", "clone", "--bare", repo_url, str(repo_path)],
                capture_output=True,
                text=True,
                env=self.get_git_env(),
            )
            return result.returncode == 0, result.stderr

    def clone_bare(self, repo_url: str, repo_path: Path) -> tuple[bool, str]:
        """Clone a repository as bare."""
        repo_path.parent.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            ["git", "clone", "--bare", repo_url, str(repo_path)],
            capture_output=True,
            text=True,
            env=self.get_git_env(),
        )
        return result.returncode == 0, result.stderr

    def scan_commits(
        self,
        repo_path: Path,
        repo_url: str,
        author_email: str,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> dict[str, list[CommitInfo]]:
        """
        Scan git log for commits by author.
        Returns {date: [CommitInfo, ...]}
        """
        if not repo_path.exists():
            return {}
        if not (repo_path / "HEAD").exists():
            return {}

        cmd = [
            "git",
            "log",
            "--all",
            f"--author={author_email}",
            "--format=%ad %H",
            "--date=iso-strict",
        ]

        if since:
            cmd.append(f"--since={since.strftime('%Y-%m-%d')}")
        if until:
            cmd.append(f"--until={until.strftime('%Y-%m-%d')}")

        result = subprocess.run(
            cmd,
            cwd=repo_path,
            capture_output=True,
            text=True,
            env=self.get_git_env(),
        )

        if result.returncode != 0:
            return {}

        repo_hash = self.config.get_repo_hash(repo_url)

        contributions: dict[str, list[CommitInfo]] = {}
        for line in result.stdout.strip().split("\n"):
            if line:
                parts = line.split(" ", 1)
                if len(parts) == 2:
                    datetime_str, commit_sha = parts
                    date_part = datetime_str[:10]
                    commit_hash = self.config.get_commit_hash(commit_sha)
                    info = CommitInfo(
                        repo_hash=repo_hash,
                        commit_hash=commit_hash,
                        commit_datetime=datetime_str,
                    )
                    contributions.setdefault(date_part, []).append(info)

        return contributions

    def get_synced_hashes(self, target_path: Path) -> set[str]:
        """
        Get already synced commit identifiers from target repo.
        Returns set of "repo_hash:commit_hash" strings.
        """
        if not target_path.exists():
            return set()

        result = subprocess.run(
            [
                "git",
                "log",
                "--all",
                f"--grep=sync({self.config.instance_name}):",
                "--format=%s",
            ],
            cwd=target_path,
            capture_output=True,
            text=True,
        )

        synced = set()
        for line in result.stdout.strip().split("\n"):
            if line and ": " in line:
                parts = line.split(": ", 1)[1].split(" ")
                if len(parts) == 2:
                    repo_hash, commit_hash = parts
                    synced.add(f"{repo_hash}:{commit_hash}")
                elif len(parts) == 1:
                    synced.add(f":{parts[0]}")

        return synced

    def get_synced_dates(self, target_path: Path) -> dict[str, int]:
        """
        Get synced commit dates from target repo.
        Returns {date_str: count} for already synced contributions.
        """
        if not target_path.exists():
            return {}

        result = subprocess.run(
            [
                "git",
                "log",
                "--all",
                f"--grep=sync({self.config.instance_name}):",
                "--format=%ad",
                "--date=short",
            ],
            cwd=target_path,
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            return {}

        by_date: dict[str, int] = {}
        for line in result.stdout.strip().split("\n"):
            if line:
                by_date[line] = by_date.get(line, 0) + 1

        return by_date

    def prepare_target_repo(self, target_path: Path) -> bool:
        """Prepare the target repository for commits."""
        repo_url = self.config.get_target_repo_url()

        if not target_path.exists():
            result = subprocess.run(
                ["git", "clone", repo_url, str(target_path)],
                capture_output=True,
                text=True,
            )

            if result.returncode != 0:
                target_path.mkdir(parents=True, exist_ok=True)
                subprocess.run(["git", "init"], cwd=target_path, capture_output=True)
                subprocess.run(
                    ["git", "remote", "add", "origin", repo_url],
                    cwd=target_path,
                    capture_output=True,
                )
        else:
            subprocess.run(
                ["git", "remote", "set-url", "origin", repo_url],
                cwd=target_path,
                capture_output=True,
            )
            subprocess.run(
                ["git", "pull", "--rebase"],
                cwd=target_path,
                capture_output=True,
            )

        # Configure git
        subprocess.run(
            ["git", "config", "user.email", self.config.gh_email],
            cwd=target_path,
            capture_output=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "Contrib Sync"],
            cwd=target_path,
            capture_output=True,
        )
        subprocess.run(
            ["git", "config", "commit.gpgsign", "false"],
            cwd=target_path,
            capture_output=True,
        )

        return True

    def create_commit(
        self,
        target_path: Path,
        message: str,
        commit_date: str,
    ) -> bool:
        """Create an empty commit with the given message and date."""
        env = os.environ.copy()
        env["GIT_AUTHOR_DATE"] = commit_date
        env["GIT_COMMITTER_DATE"] = commit_date

        result = subprocess.run(
            ["git", "commit", "--allow-empty", "-m", message],
            cwd=target_path,
            env=env,
            capture_output=True,
        )

        return result.returncode == 0

    def push_target_repo(self, target_path: Path) -> tuple[bool, str]:
        """Push the target repo to origin."""
        result = subprocess.run(
            ["git", "push", "-u", "origin", "HEAD:main", "--force"],
            cwd=target_path,
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            result = subprocess.run(
                ["git", "push", "-u", "origin", "HEAD:master", "--force"],
                cwd=target_path,
                capture_output=True,
                text=True,
            )

        return result.returncode == 0, result.stderr

    def get_all_commits(self, repo_path: Path) -> list[str]:
        """Get all commit hashes from a repository."""
        result = subprocess.run(
            ["git", "log", "--all", "--format=%H"],
            cwd=repo_path,
            capture_output=True,
            text=True,
            env=self.get_git_env(),
        )

        if result.returncode != 0:
            return []

        return [line for line in result.stdout.strip().split("\n") if line]

    def get_commit_details(self, repo_path: Path, commit_sha: str) -> dict | None:
        """Get details for a specific commit."""
        result = subprocess.run(
            [
                "git",
                "log",
                "-1",
                "--format=%H%n%h%n%s%n%an%n%ae%n%ad",
                "--date=short",
                commit_sha,
            ],
            cwd=repo_path,
            capture_output=True,
            text=True,
            env=self.get_git_env(),
        )

        if result.returncode != 0:
            return None

        lines = result.stdout.strip().split("\n")
        if len(lines) >= 6:
            return {
                "full_hash": lines[0],
                "short_hash": lines[1],
                "subject": lines[2],
                "author_name": lines[3],
                "author_email": lines[4],
                "date": lines[5],
            }

        return None
