"""
Repository management commands for git-contrib-sync.
"""
import shutil

import typer
from rich.console import Console
from rich.table import Table

from ..config import Config
from ..git import GitOperations

repo_app = typer.Typer(help="Manage tracked repositories")
console = Console()


@repo_app.command("add")
def repo_add(
    url: str = typer.Argument(..., help="Git repo URL (SSH or HTTPS)"),
):
    """Add a repository to track."""
    config = Config()
    config.load()

    if not config.add_repo(url):
        console.print(f"[yellow]Repo already tracked: {url}[/yellow]")
        return

    git = GitOperations(config)
    repo_path = config.get_repo_local_path(url)

    console.print(f"Cloning {url}...")
    console.print(f"  \u2192 {repo_path}")

    success, error = git.clone_bare(url, repo_path)

    if not success:
        config.remove_repo(url)
        console.print("[red]Clone failed:[/red]")
        console.print(error)
        raise typer.Exit(1)

    config.save()

    if config.instance_name:
        repo_hash = config.get_repo_hash(url)
        console.print(f"[green]\u2713 Added: {url}[/green]")
        console.print(f"  Repo hash: [cyan]{repo_hash}[/cyan]")
    else:
        console.print(f"[green]\u2713 Added: {url}[/green]")


@repo_app.command("remove")
def repo_remove(
    url: str = typer.Argument(..., help="Git repo URL to remove"),
):
    """Remove a repository from tracking."""
    config = Config()
    config.load()

    if not config.remove_repo(url):
        console.print(f"[yellow]Repo not tracked: {url}[/yellow]")
        return

    config.save()

    repo_path = config.get_repo_local_path(url)
    if repo_path.exists():
        shutil.rmtree(repo_path)

    console.print(f"[green]\u2713 Removed: {url}[/green]")


@repo_app.command("list")
def repo_list():
    """List tracked repositories."""
    config = Config()
    config.load()

    repos = config.repos

    if not repos:
        console.print("[yellow]No repos tracked. Add with:[/yellow]")
        console.print("  git-contrib-sync repo add <url>")
        return

    table = Table(title="Tracked Repositories")
    table.add_column("#", style="dim")
    table.add_column("URL")
    table.add_column("Hash", style="cyan")
    table.add_column("Local", style="dim")

    for i, url in enumerate(repos, 1):
        repo_path = config.get_repo_local_path(url)
        exists = "\u2713" if repo_path.exists() else "\u2717"
        repo_hash = config.get_repo_hash(url) if config.instance_name else "-"
        table.add_row(str(i), url, repo_hash, exists)

    console.print(table)
