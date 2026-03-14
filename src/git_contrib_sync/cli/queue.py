"""
Queue management commands for git-contrib-sync.
"""
import typer
from rich.console import Console
from rich.table import Table

from ..config import Config
from ..git import GitOperations
from ..queue import SyncQueue
from ..state import SyncState
from ..stats import ContributionGraph, RepoStats

queue_app = typer.Typer(help="Manage the sync queue")
console = Console()


def _get_services() -> tuple[Config, SyncQueue, SyncState, GitOperations]:
    """Get initialized services."""
    config = Config()
    config.load()
    queue = SyncQueue(config.queue_file)
    state = SyncState(config.state_file)
    git = GitOperations(config)
    return config, queue, state, git


@queue_app.command("show")
def queue_show(
    graph: bool = typer.Option(
        True,
        "--graph/--no-graph",
        "-g/-G",
        help="Show contribution graph",
    ),
):
    """Show queue status and contribution graph."""
    config, queue, state, git = _get_services()

    # Queue summary
    queue_size = queue.size()
    today_pushed = state.get_today_push_count()
    remaining = state.get_remaining_today(config.max_commits_per_day)

    console.print("[bold]Queue Status[/bold]\n")

    table = Table(show_header=False)
    table.add_column("Key", style="cyan")
    table.add_column("Value")

    table.add_row("Queued commits", str(queue_size))
    table.add_row("Pushed today", str(today_pushed))
    table.add_row("Remaining today", str(remaining))
    table.add_row("Max per day", str(config.max_commits_per_day))
    table.add_row("Batch size", f"{config.batch_size_min}-{config.batch_size_max}")

    console.print(table)

    # By-date breakdown
    by_date = queue.get_by_date()
    if by_date:
        console.print("\n[bold]Queued by Date[/bold]\n")

        date_table = Table()
        date_table.add_column("Date")
        date_table.add_column("Commits", justify="right")

        # Show first and last 5 dates
        dates = list(by_date.items())
        if len(dates) <= 10:
            for date, count in dates:
                date_table.add_row(date, str(count))
        else:
            for date, count in dates[:5]:
                date_table.add_row(date, str(count))
            date_table.add_row("...", "...")
            for date, count in dates[-5:]:
                date_table.add_row(date, str(count))

        console.print(date_table)

    # Contribution graph
    if graph and by_date:
        console.print("\n[bold]Queued Contributions[/bold]\n")
        contrib_graph = ContributionGraph(weeks=26)
        contrib_graph.render(by_date, console)


@queue_app.command("clear")
def queue_clear(
    force: bool = typer.Option(
        False,
        "--force",
        "-f",
        help="Skip confirmation prompt",
    ),
):
    """Clear all commits from the queue."""
    config, queue, state, git = _get_services()

    queue_size = queue.size()

    if queue_size == 0:
        console.print("[yellow]Queue is already empty.[/yellow]")
        return

    if not force:
        if not typer.confirm(f"Clear {queue_size} commits from queue?"):
            raise typer.Abort()

    cleared = queue.clear()
    console.print(f"[green]\u2713 Cleared {cleared} commits from queue.[/green]")


@queue_app.command("process")
def queue_process(
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        "-n",
        help="Show what would be done without making changes",
    ),
    force: bool = typer.Option(
        False,
        "--force",
        "-f",
        help="Process even if daily limit is reached",
    ),
):
    """Process queued commits (push a batch)."""
    config, queue, state, git = _get_services()

    # Check config
    missing = config.validate()
    if missing:
        console.print(f"[red]Missing config: {', '.join(missing)}[/red]")
        console.print("Run [cyan]git-contrib-sync setup[/cyan] first.")
        raise typer.Exit(1)

    queue_size = queue.size()

    if queue_size == 0:
        console.print("[yellow]Queue is empty. Nothing to process.[/yellow]")
        return

    # Check daily limit
    remaining = state.get_remaining_today(config.max_commits_per_day)

    if remaining <= 0 and not force:
        console.print(
            f"[yellow]Daily limit reached ({config.max_commits_per_day} commits).[/yellow]"
        )
        console.print("Use --force to override.")
        return

    # Calculate batch size
    batch_size = queue.get_random_batch_size(
        config.batch_size_min,
        config.batch_size_max,
    )

    # Don't exceed remaining daily limit (unless force)
    if not force:
        batch_size = min(batch_size, remaining)

    # Don't exceed queue size
    batch_size = min(batch_size, queue_size)

    console.print(f"Processing batch of [cyan]{batch_size}[/cyan] commits...")

    if dry_run:
        commits = queue.peek(batch_size)
        console.print(f"\n[yellow]Dry run: Would push {len(commits)} commits:[/yellow]")
        for commit in commits[:5]:
            console.print(f"  {commit.repo_hash}:{commit.commit_hash} ({commit.commit_datetime[:10]})")
        if len(commits) > 5:
            console.print(f"  ... and {len(commits) - 5} more")
        return

    # Pop commits from queue
    commits = queue.pop(batch_size)

    if not commits:
        console.print("[yellow]No commits to process.[/yellow]")
        return

    # Prepare target repo
    console.print("Preparing target repo...")
    git.prepare_target_repo(config.target_repo_dir)

    # Create commits
    created = 0
    for commit in commits:
        msg = f"sync({config.instance_name}): {commit.repo_hash} {commit.commit_hash}"
        if git.create_commit(config.target_repo_dir, msg, commit.commit_datetime):
            created += 1

    if created > 0:
        # Push
        console.print("Pushing to github.com...")
        success, error = git.push_target_repo(config.target_repo_dir)

        if success:
            state.add_push_count(created)
            console.print(f"\n[green]\u2713 Pushed {created} commits![/green]")
            console.print(f"  Queue remaining: {queue.size()}")
            console.print(f"  Daily total: {state.get_today_push_count()}/{config.max_commits_per_day}")
        else:
            console.print(f"[red]Push failed: {error}[/red]")
            raise typer.Exit(1)
    else:
        console.print("[yellow]No commits were created.[/yellow]")


@queue_app.command("stats")
def queue_stats():
    """Show repository sync statistics."""
    config, queue, state, git = _get_services()

    if not config.repos:
        console.print("[yellow]No repos tracked.[/yellow]")
        return

    stats = RepoStats(config, queue, git)
    stats.render_repo_table(console)
