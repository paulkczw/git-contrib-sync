"""
CLI module for git-contrib-sync.
"""
import typer
from rich.console import Console

from ..config import Config
from ..git import GitOperations
from ..queue import SyncQueue
from ..state import SyncState
from .queue import queue_app
from .repo import repo_app
from .setup import setup
from .sync import backfill, backref, check, graph, pull, reset, status, sync

# Main app
app = typer.Typer(help="Sync contributions from any git host (Codeberg, GitHub, Bitbucket, ...) to github.com")

# Console for output
console = Console()


def get_services() -> tuple[Config, SyncState, GitOperations]:
    """Get initialized services."""
    config = Config()
    config.load()
    state = SyncState(config.state_file)
    git = GitOperations(config)
    return config, state, git


def get_config_or_exit() -> Config:
    """Get config or exit with helpful message."""
    config = Config()
    config.load()
    missing = config.validate()

    if missing:
        console.print(f"[red]Missing config: {', '.join(missing)}[/red]")
        console.print("Run [cyan]git-contrib-sync setup[/cyan] first.")
        raise typer.Exit(1)

    return config


# Register commands
app.command()(setup)
app.command()(pull)
app.command()(sync)
app.command()(backfill)
app.command()(status)
app.command()(backref)
app.command()(reset)
app.command()(check)
app.command()(graph)

# Register sub-apps
app.add_typer(repo_app, name="repo")
app.add_typer(queue_app, name="queue")

__all__ = ["app", "console", "get_services", "get_config_or_exit"]
