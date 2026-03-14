"""
Setup command for git-contrib-sync.
"""
import typer
from rich.console import Console

from ..config import Config

console = Console()


def setup():
    """Configure github.com credentials and git identity."""
    console.print("[bold]Git Contribution Sync Setup[/bold]\n")

    config = Config()
    config.load()

    console.print("[cyan]Instance Configuration[/cyan]")

    config.instance_name = typer.prompt(
        "Instance name (e.g. codeberg, work-gitlab, used in commit messages)",
        default=config.instance_name,
    )

    console.print("\n[cyan]Git Identity (used to filter commits)[/cyan]")

    config.git_email = typer.prompt(
        "Your Git email (as used in commits on the source git host)",
        default=config.git_email,
    )

    console.print("\n[cyan]SSH Key (optional, for private repos)[/cyan]")

    ssh_key = typer.prompt(
        "Path to SSH key (leave empty to use default)",
        default=config.ssh_key or "",
    )
    config.ssh_key = ssh_key if ssh_key else None

    console.print("\n[cyan]GitHub.com Configuration[/cyan]")

    config.gh_email = typer.prompt(
        "Your GitHub.com email (must be verified in your account)",
        default=config.gh_email,
    )

    config.gh_token = typer.prompt(
        "GitHub.com Personal Access Token (needs repo scope)",
        default=config.gh_token,
        hide_input=True,
    )

    config.target_repo = typer.prompt(
        "Target repo for sync commits (e.g. username/contrib-sync)",
        default=config.target_repo,
    )

    config.save()
    console.print("\n[green]\u2713 Configuration saved![/green]")
    console.print(f"  Config: {config.config_file}")
    console.print("\nNext: Add repos with [cyan]git-contrib-sync repo add <url>[/cyan]")
