"""
Sync-related commands for gh-contrib-sync.
"""
import shutil
from datetime import datetime

import typer
from rich.console import Console
from rich.table import Table

from ..config import Config
from ..git import GitOperations
from ..queue import SyncQueue
from ..state import SyncState
from ..sync import SyncService

console = Console()


def _get_config_or_exit() -> Config:
    """Get config or exit with helpful message."""
    config = Config()
    config.load()
    missing = config.validate()

    if missing:
        console.print(f"[red]Missing config: {', '.join(missing)}[/red]")
        console.print("Run [cyan]gh-contrib-sync setup[/cyan] first.")
        raise typer.Exit(1)

    return config


def _get_services(config: Config) -> tuple[SyncState, GitOperations, SyncQueue, SyncService]:
    """Get initialized services."""
    state = SyncState(config.state_file)
    git = GitOperations(config)
    queue = SyncQueue(config.queue_file)
    sync_service = SyncService(config, state, git, queue, console)
    return state, git, queue, sync_service


def pull():
    """Pull latest changes for all tracked repos."""
    config = _get_config_or_exit()
    repos = config.repos

    if not repos:
        console.print("[yellow]No repos tracked.[/yellow]")
        return

    console.print(f"Updating {len(repos)} repos...\n")

    git = GitOperations(config)

    for url in repos:
        repo_path = config.get_repo_local_path(url)
        success, error = git.clone_or_pull(url, repo_path)

        if success:
            console.print(f"[green]\u2713[/green] {url}")
        else:
            console.print(f"[red]\u2717[/red] {url}")
            if error:
                console.print(f"  {error}")

    console.print("\n[green]Done![/green]")


def sync(
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        "-n",
        help="Show what would be done without making changes",
    ),
):
    """Sync contributions since last sync."""
    config = _get_config_or_exit()

    if not config.repos:
        console.print("[red]No repos tracked. Add repos first.[/red]")
        raise typer.Exit(1)

    state, git, queue, sync_service = _get_services(config)

    if state.last_sync is None:
        console.print("[yellow]No previous sync. Run 'backfill' first.[/yellow]")
        raise typer.Exit(1)

    sync_service.sync(dry_run=dry_run)


def backfill(
    until: str = typer.Option(
        ...,
        "--until",
        "-u",
        help="Backfill until this date (YYYY-MM-DD)",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        "-n",
        help="Show what would be done without making changes",
    ),
):
    """Sync historical contributions up to a specific date."""
    config = _get_config_or_exit()

    if not config.repos:
        console.print("[red]No repos tracked. Add repos first.[/red]")
        raise typer.Exit(1)

    try:
        until_date = datetime.strptime(until, "%Y-%m-%d")
    except ValueError:
        console.print("[red]Invalid date format. Use YYYY-MM-DD[/red]")
        raise typer.Exit(1)

    state, git, queue, sync_service = _get_services(config)

    # Show preview
    all_contributions = sync_service.scan_all_repos(since=until_date, until=datetime.now())

    if all_contributions:
        table = Table(title="Sample (first 10 days)")
        table.add_column("Date")
        table.add_column("Commits", justify="right")

        for date_str in sorted(all_contributions.keys())[:10]:
            table.add_row(date_str, str(len(all_contributions[date_str])))

        console.print(table)
        console.print()

        if not dry_run:
            if not typer.confirm("Proceed with sync?"):
                raise typer.Abort()

    sync_service.backfill(until_date, dry_run=dry_run)


def status():
    """Show current configuration and sync status."""
    config = Config()
    config.load()

    state = SyncState(config.state_file)
    queue = SyncQueue(config.queue_file)

    console.print("[bold]Configuration[/bold]")

    table = Table(show_header=False)
    table.add_column("Key", style="cyan")
    table.add_column("Value")

    table.add_row("Instance Name", config.instance_name or "[red]not set[/red]")
    table.add_row("Git Email", config.git_email or "[red]not set[/red]")
    table.add_row("SSH Key", config.ssh_key or "[dim]default[/dim]")
    table.add_row("GitHub Email", config.gh_email or "[red]not set[/red]")
    table.add_row("GitHub Token", "***" if config.gh_token else "[red]not set[/red]")
    table.add_row("Target Repo", config.target_repo or "[red]not set[/red]")
    table.add_row("Tracked Repos", str(len(config.repos)))

    console.print(table)

    console.print("\n[bold]Sync State[/bold]")

    if state.last_sync:
        console.print(f"Last sync: [cyan]{state.last_sync}[/cyan]")
    else:
        console.print("No sync performed yet")

    console.print("\n[bold]Queue Status[/bold]")
    console.print(f"Queued commits: [cyan]{queue.size()}[/cyan]")
    console.print(f"Pushed today: [cyan]{state.get_today_push_count()}[/cyan]/{config.max_commits_per_day}")

    console.print(f"\nConfig dir: [dim]{config.config_dir}[/dim]")


def backref(
    repo_hash: str = typer.Argument(..., help="Anonymized repo hash (e.g. de2fba96)"),
    commit_hash: str = typer.Argument(..., help="Anonymized commit hash (e.g. f78ae7a7)"),
):
    """
    Reverse lookup: find original repo and commit from anonymized hashes.

    Example: gh-contrib-sync backref de2fba96 f78ae7a7
    """
    config = _get_config_or_exit()
    repos = config.repos

    if not repos:
        console.print("[red]No repos tracked.[/red]")
        raise typer.Exit(1)

    console.print(
        f"Searching for repo=[cyan]{repo_hash}[/cyan] commit=[cyan]{commit_hash}[/cyan]...\n"
    )

    # Find matching repo
    found_repo = None
    for url in repos:
        if config.get_repo_hash(url) == repo_hash:
            found_repo = url
            break

    if not found_repo:
        console.print(f"[red]No repo found matching hash: {repo_hash}[/red]")
        console.print("\nTracked repos and their hashes:")
        for url in repos:
            h = config.get_repo_hash(url)
            console.print(f"  {h} \u2192 {url}")
        raise typer.Exit(1)

    console.print(f"[green]\u2713 Repo found:[/green] {found_repo}\n")

    # Search for commit
    repo_path = config.get_repo_local_path(found_repo)

    if not repo_path.exists():
        console.print("[red]Repo not cloned locally. Run 'pull' first.[/red]")
        raise typer.Exit(1)

    console.print("Searching commits (this may take a moment)...")

    git = GitOperations(config)
    commits = git.get_all_commits(repo_path)

    found_commit = None
    for sha in commits:
        if config.get_commit_hash(sha) == commit_hash:
            found_commit = sha
            break

    if not found_commit:
        console.print(f"\n[red]No commit found matching hash: {commit_hash}[/red]")
        console.print(f"  Checked {len(commits)} commits in repo")
        raise typer.Exit(1)

    details = git.get_commit_details(repo_path, found_commit)

    if details:
        console.print(f"\n[green]\u2713 Commit found![/green]\n")

        table = Table(show_header=False)
        table.add_column("Key", style="cyan")
        table.add_column("Value")

        table.add_row("Repo", found_repo)
        table.add_row("Commit", details["full_hash"])
        table.add_row("Short", details["short_hash"])
        table.add_row("Date", details["date"])
        table.add_row("Author", f"{details['author_name']} <{details['author_email']}>")
        table.add_row("Subject", details["subject"])

        console.print(table)
    else:
        console.print(f"\n[green]\u2713 Commit found:[/green] {found_commit}")


def reset(
    force: bool = typer.Option(
        False,
        "--force",
        "-f",
        help="Skip confirmation prompt",
    ),
):
    """Reset sync state and target repo (keeps tracked repos and config)."""
    config = Config()
    config.load()

    if not force:
        if not typer.confirm(
            "This will delete the target repo and reset sync state. Continue?"
        ):
            raise typer.Abort()

    target_path = config.target_repo_dir
    if target_path.exists():
        shutil.rmtree(target_path)
        console.print("[green]\u2713[/green] Deleted target repo")

    state = SyncState(config.state_file)
    state.reset()
    console.print("[green]\u2713[/green] Reset sync state")

    console.print("\nYou can now run [cyan]backfill[/cyan] again.")
