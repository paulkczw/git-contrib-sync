"""
Sync service for gh-contrib-sync.
"""
from datetime import datetime
from typing import Callable

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

from .config import Config
from .git import GitOperations
from .models import CommitInfo
from .queue import SyncQueue
from .state import SyncState


class SyncService:
    """Main service for syncing contributions."""

    def __init__(
        self,
        config: Config,
        state: SyncState,
        git: GitOperations,
        queue: SyncQueue,
        console: Console | None = None,
    ):
        self.config = config
        self.state = state
        self.git = git
        self.queue = queue
        self.console = console or Console()

    def pull_all_repos(
        self,
        on_success: Callable[[str], None] | None = None,
        on_error: Callable[[str, str], None] | None = None,
    ) -> None:
        """Pull latest changes for all tracked repos."""
        for url in self.config.repos:
            repo_path = self.config.get_repo_local_path(url)
            success, error = self.git.clone_or_pull(url, repo_path)

            if success and on_success:
                on_success(url)
            elif not success and on_error:
                on_error(url, error)

    def scan_all_repos(
        self,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> dict[str, list[CommitInfo]]:
        """Scan all repos for commits and merge results."""
        all_contributions: dict[str, list[CommitInfo]] = {}

        for url in self.config.repos:
            repo_path = self.config.get_repo_local_path(url)
            contributions = self.git.scan_commits(
                repo_path=repo_path,
                repo_url=url,
                author_email=self.config.git_email,
                since=since,
                until=until,
            )

            for date, infos in contributions.items():
                all_contributions.setdefault(date, []).extend(infos)

        return all_contributions

    def scan_all_repos_with_url(
        self,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> list[tuple[str, CommitInfo]]:
        """Scan all repos and return commits with their repo URLs."""
        all_commits: list[tuple[str, CommitInfo]] = []

        for url in self.config.repos:
            repo_path = self.config.get_repo_local_path(url)
            contributions = self.git.scan_commits(
                repo_path=repo_path,
                repo_url=url,
                author_email=self.config.git_email,
                since=since,
                until=until,
            )

            for infos in contributions.values():
                for info in infos:
                    all_commits.append((url, info))

        # Sort by commit datetime
        all_commits.sort(key=lambda x: x[1].commit_datetime)
        return all_commits

    def add_to_queue(
        self,
        commits: list[tuple[str, CommitInfo]],
        skip_synced: bool = True,
    ) -> tuple[int, int]:
        """
        Add commits to the queue, optionally skipping already synced ones.
        Returns (added_count, skipped_count).
        """
        if skip_synced:
            synced = self.git.get_synced_hashes(self.config.target_repo_dir)
            filtered = []
            skipped = 0
            for url, info in commits:
                key = f"{info.repo_hash}:{info.commit_hash}"
                if key in synced:
                    skipped += 1
                else:
                    filtered.append((url, info))
            added = self.queue.add(filtered)
            return added, skipped
        else:
            added = self.queue.add(commits)
            return added, 0

    def create_dummy_commits(
        self,
        contributions: dict[str, list[CommitInfo]],
        dry_run: bool = False,
    ) -> tuple[int, int]:
        """
        Create dummy commits for contributions.
        Returns (created_count, skipped_count).
        """
        if not contributions:
            return 0, 0

        target_path = self.config.target_repo_dir

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=self.console,
        ) as progress:
            task = progress.add_task("Preparing target repo...", total=None)

            if not dry_run:
                self.git.prepare_target_repo(target_path)

            progress.update(task, description="Checking already synced commits...")

            synced = self.git.get_synced_hashes(target_path)

            progress.update(task, description="Creating commits...")

            commit_count = 0
            skipped = 0

            for date_str in sorted(contributions.keys()):
                for info in contributions[date_str]:
                    sync_key = f"{info.repo_hash}:{info.commit_hash}"
                    if sync_key in synced:
                        skipped += 1
                        continue

                    commit_msg = f"sync({self.config.instance_name}): {info.repo_hash} {info.commit_hash}"

                    if not dry_run:
                        self.git.create_commit(
                            target_path,
                            commit_msg,
                            info.commit_datetime,
                        )

                    commit_count += 1

                progress.update(task, description=f"Creating commits... {date_str}")

            if not dry_run and commit_count > 0:
                progress.update(task, description="Pushing to github.com...")
                success, error = self.git.push_target_repo(target_path)
                if not success:
                    raise RuntimeError(f"Push failed: {error}")

        return commit_count, skipped

    def sync(self, dry_run: bool = False) -> int:
        """
        Sync contributions since last sync.
        Adds commits to queue and triggers processing.
        Returns number of commits added to queue.
        """
        if self.state.last_sync is None:
            raise ValueError("No previous sync. Run backfill first.")

        last_sync = self.state.last_sync
        today = datetime.now()

        self.console.print(f"[bold]Syncing since {last_sync.date()}[/bold]\n")

        # Pull repos
        self.console.print("Updating repos...")
        self.pull_all_repos(
            on_success=lambda url: self.console.print(f"[green]\u2713[/green] {url}"),
            on_error=lambda url, err: self.console.print(
                f"[yellow]Warning: {url}: {err}[/yellow]"
            ),
        )

        # Scan repos
        all_commits = self.scan_all_repos_with_url(since=last_sync, until=today)

        self.console.print(f"\nFound [cyan]{len(all_commits)}[/cyan] new commits\n")

        if not all_commits:
            self.console.print("Nothing to sync.")
            return 0

        # Add to queue
        if dry_run:
            self.console.print(
                f"[yellow]Dry run: Would add {len(all_commits)} commits to queue[/yellow]"
            )
            return len(all_commits)

        added, skipped = self.add_to_queue(all_commits)

        if skipped > 0:
            self.console.print(
                f"Skipped [yellow]{skipped}[/yellow] already synced commits"
            )

        if added > 0:
            self.state.update_last_sync(today)
            self.console.print(f"[green]\u2713 Added {added} commits to queue![/green]")
            self.console.print(f"  Queue size: {self.queue.size()}")
            self.console.print("\nRun [cyan]gh-contrib-sync queue process[/cyan] to push.")
        else:
            self.console.print("[yellow]No new commits to queue.[/yellow]")

        return added

    def backfill(self, until_date: datetime, dry_run: bool = False) -> int:
        """
        Backfill contributions from until_date to today.
        Adds commits to queue.
        Returns number of commits added to queue.
        """
        today = datetime.now()

        self.console.print(
            f"[bold]Backfilling from {until_date.date()} to {today.date()}[/bold]\n"
        )

        # Pull repos
        self.console.print("Updating repos...")
        self.pull_all_repos(
            on_error=lambda url, err: self.console.print(
                f"[yellow]Warning: {url}: {err}[/yellow]"
            )
        )

        # Scan repos
        self.console.print(
            f"\nScanning {len(self.config.repos)} repos for commits by {self.config.git_email}..."
        )

        all_commits = self.scan_all_repos_with_url(since=until_date, until=today)

        self.console.print(f"Found [cyan]{len(all_commits)}[/cyan] commits\n")

        if not all_commits:
            return 0

        # Add to queue
        if dry_run:
            self.console.print(
                f"[yellow]Dry run: Would add {len(all_commits)} commits to queue[/yellow]"
            )
            return len(all_commits)

        added, skipped = self.add_to_queue(all_commits)

        if skipped > 0:
            self.console.print(
                f"Skipped [yellow]{skipped}[/yellow] already synced commits"
            )

        if added > 0:
            self.state.update_last_sync(today)
            self.console.print(f"\n[green]\u2713 Added {added} commits to queue![/green]")
            self.console.print(f"  Queue size: {self.queue.size()}")
            self.console.print("\nRun [cyan]gh-contrib-sync queue process[/cyan] to push.")
        else:
            self.console.print("[yellow]No new commits to queue.[/yellow]")

        return added
