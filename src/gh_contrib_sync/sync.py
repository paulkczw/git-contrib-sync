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
from .state import SyncState


class SyncService:
    """Main service for syncing contributions."""

    def __init__(
        self,
        config: Config,
        state: SyncState,
        git: GitOperations,
        console: Console | None = None,
    ):
        self.config = config
        self.state = state
        self.git = git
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
        Returns number of commits created.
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
        all_contributions = self.scan_all_repos(since=last_sync, until=today)

        total_commits = sum(len(infos) for infos in all_contributions.values())
        self.console.print(f"\nFound [cyan]{total_commits}[/cyan] new commits\n")

        if not all_contributions:
            self.console.print("Nothing to sync.")
            return 0

        # Create commits
        commit_count, skipped = self.create_dummy_commits(all_contributions, dry_run)

        if skipped > 0:
            self.console.print(
                f"Skipped [yellow]{skipped}[/yellow] already synced commits"
            )

        if dry_run:
            self.console.print(
                f"[yellow]Dry run: Would create {commit_count} commits[/yellow]"
            )
        elif commit_count > 0:
            self.state.update_last_sync(today)
            self.console.print(f"\n[green]\u2713 Created {commit_count} commits![/green]")
        else:
            self.console.print("[yellow]No new commits to push.[/yellow]")

        return commit_count

    def backfill(self, until_date: datetime, dry_run: bool = False) -> int:
        """
        Backfill contributions from until_date to today.
        Returns number of commits created.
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

        all_contributions = self.scan_all_repos(since=until_date, until=today)

        total_commits = sum(len(infos) for infos in all_contributions.values())
        self.console.print(
            f"Found [cyan]{len(all_contributions)}[/cyan] days with contributions"
        )
        self.console.print(f"Total commits: [cyan]{total_commits}[/cyan]\n")

        if not all_contributions:
            return 0

        # Create commits
        commit_count, skipped = self.create_dummy_commits(all_contributions, dry_run)

        if skipped > 0:
            self.console.print(
                f"Skipped [yellow]{skipped}[/yellow] already synced commits"
            )

        if dry_run:
            self.console.print(
                f"[yellow]Dry run: Would create {commit_count} commits[/yellow]"
            )
        elif commit_count > 0:
            self.state.update_last_sync(today)
            self.console.print(f"\n[green]\u2713 Created {commit_count} commits![/green]")
        else:
            self.console.print("[yellow]No new commits to push.[/yellow]")

        return commit_count
