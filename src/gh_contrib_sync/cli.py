"""
GitHub Contribution Sync CLI

Syncs contribution stats from GitHub Enterprise repos to github.com
by scanning local git history and creating dummy commits.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import NamedTuple, Optional

import typer
from rich.console import Console
from rich.table import Table
from rich.progress import Progress, SpinnerColumn, TextColumn

app = typer.Typer(help="Sync GitHub Enterprise contributions to github.com")
repo_app = typer.Typer(help="Manage tracked repositories")
app.add_typer(repo_app, name="repo")

console = Console()

# Config paths - can be overridden via env var (useful for Docker)
CONFIG_DIR = Path(
    os.environ.get("GH_CONTRIB_SYNC_CONFIG", Path.home() / ".config" / "gh-contrib-sync")
)
CONFIG_FILE = CONFIG_DIR / "config.json"
STATE_FILE = CONFIG_DIR / "state.json"
REPOS_DIR = CONFIG_DIR / "repos"


class CommitInfo(NamedTuple):
    """Information about a commit to sync."""
    repo_hash: str
    commit_hash: str
    commit_datetime: str


# ------------------------------------------------------------------------------
# Config Management
# ------------------------------------------------------------------------------


def load_config() -> dict:
    """Load configuration from file."""
    if not CONFIG_FILE.exists():
        return {"repos": []}
    return json.loads(CONFIG_FILE.read_text())


def save_config(config: dict) -> None:
    """Save configuration to file."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(config, indent=2))
    CONFIG_FILE.chmod(0o600)


def load_state() -> dict:
    """Load sync state from file."""
    if not STATE_FILE.exists():
        return {}
    return json.loads(STATE_FILE.read_text())


def save_state(state: dict) -> None:
    """Save sync state to file."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2))


def get_config_or_exit() -> dict:
    """Get config or exit with helpful message."""
    config = load_config()
    required = ["gh_token", "target_repo", "git_email", "instance_name", "gh_email"]
    missing = [k for k in required if not config.get(k)]

    if missing:
        console.print(f"[red]Missing config: {', '.join(missing)}[/red]")
        console.print("Run [cyan]gh-contrib-sync setup[/cyan] first.")
        raise typer.Exit(1)

    return config


def get_git_env() -> dict:
    """Get environment with SSH key configured if set."""
    env = os.environ.copy()
    config = load_config()

    if config.get("ssh_key"):
        ssh_key_path = Path(config["ssh_key"]).expanduser()
        env["GIT_SSH_COMMAND"] = f'ssh -i "{ssh_key_path}" -o IdentitiesOnly=yes'

    return env


def anonymize_hash(value: str, salt: str) -> str:
    """Hash a value for privacy."""
    salted = f"{salt}:{value}"
    return hashlib.sha256(salted.encode()).hexdigest()[:8]


def get_repo_hash(repo_url: str, instance_name: str) -> str:
    """Get anonymized hash for a repo URL."""
    return anonymize_hash(repo_url, instance_name)


def get_commit_hash(commit_hash: str, instance_name: str) -> str:
    """Get anonymized hash for a commit."""
    return anonymize_hash(commit_hash, instance_name)


# ------------------------------------------------------------------------------
# Git Operations
# ------------------------------------------------------------------------------


def get_synced_hashes(target_path: Path, instance_name: str) -> set[str]:
    """
    Get already synced commit identifiers from target repo.
    Returns set of "repo_hash:commit_hash" strings.
    """
    if not target_path.exists():
        return set()

    result = subprocess.run(
        ["git", "log", "--all", f"--grep=sync({instance_name}):", "--format=%s"],
        cwd=target_path,
        capture_output=True,
        text=True,
    )

    synced = set()
    for line in result.stdout.strip().split("\n"):
        # sync(job): repo_hash commit_hash -> extract "repo_hash:commit_hash"
        if line and ": " in line:
            parts = line.split(": ", 1)[1].split(" ")
            if len(parts) == 2:
                repo_hash, commit_hash = parts
                synced.add(f"{repo_hash}:{commit_hash}")
            elif len(parts) == 1:
                # Backwards compatibility: old format without repo hash
                synced.add(f":{parts[0]}")

    return synced


def clone_or_pull_repo(repo_url: str, repo_path: Path) -> tuple[bool, str]:
    """Clone repo if not exists, otherwise fetch updates."""
    if repo_path.exists():
        result = subprocess.run(
            ["git", "fetch", "origin", "+refs/heads/*:refs/heads/*", "--prune"],
            cwd=repo_path,
            capture_output=True,
            text=True,
            env=get_git_env(),
        )
        return result.returncode == 0, result.stderr
    else:
        repo_path.parent.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            ["git", "clone", "--bare", repo_url, str(repo_path)],
            capture_output=True,
            text=True,
            env=get_git_env(),
        )
        return result.returncode == 0, result.stderr


def get_repo_local_path(repo_url: str) -> Path:
    """Convert repo URL to local path."""
    # Extract repo identifier from URL
    match = re.search(r"[/@]([^/:]+)[/:](.+?)(?:\.git)?$", repo_url)
    if match:
        host = match.group(1)
        path = match.group(2)
        # Sanitize for Windows: remove/replace problematic chars
        name = f"{host}_{path}"
        name = re.sub(r'[<>:"/\\|?*@~]', "_", name)  # Windows forbidden + @ ~
        name = re.sub(r"_+", "_", name)  # Collapse multiple underscores
        return REPOS_DIR / f"{name}.git"
    else:
        # Fallback: hash the URL
        return REPOS_DIR / f"{hashlib.md5(repo_url.encode()).hexdigest()}.git"


def scan_repo_commits(
    repo_path: Path,
    repo_url: str,
    author_email: str,
    instance_name: str,
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
) -> dict[str, list[CommitInfo]]:
    """
    Scan git log for commits by author.
    Returns {date: [CommitInfo(repo_hash, commit_hash), ...]}
    """
    if not repo_path.exists():
        console.print(f"[red]ERROR: repo_path does not exist: {repo_path}[/red]")
        return {}
    if not (repo_path / "HEAD").exists():
        console.print(f"[red]ERROR: not a git repo (no HEAD): {repo_path}[/red]")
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
        env=get_git_env(),
    )

    if result.returncode != 0:
        return {}

    # Get anonymized repo hash
    repo_hash = get_repo_hash(repo_url, instance_name)

    # Group commits by day
    contributions: dict[str, list[CommitInfo]] = {}
    for line in result.stdout.strip().split("\n"):
        if line:
            parts = line.split(" ", 1)
            if len(parts) == 2:
                datetime_str, commit_sha = parts
                date_part = datetime_str[:10]
                commit_hash = get_commit_hash(commit_sha, instance_name)
                info = CommitInfo(repo_hash=repo_hash, commit_hash=commit_hash, commit_datetime=datetime_str)
                contributions.setdefault(date_part, []).append(info)

    return contributions


def create_dummy_commits(
    contributions: dict[str, list[CommitInfo]],
    target_repo: str,
    gh_email: str,
    gh_token: str,
    instance_name: str,
    dry_run: bool = False,
) -> int:
    """
    Create dummy commits for each contribution day and push to target repo.
    Returns number of commits created.
    """
    if not contributions:
        console.print("[yellow]No contributions to sync.[/yellow]")
        return 0

    # Use a persistent local repo for the target
    target_path = CONFIG_DIR / "target-repo"
    repo_url = f"https://{gh_token}@github.com/{target_repo}.git"

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        task = progress.add_task("Preparing target repo...", total=None)

        if not target_path.exists():
            # Clone or init
            result = subprocess.run(
                ["git", "clone", repo_url, str(target_path)],
                capture_output=True,
                text=True,
            )

            if result.returncode != 0:
                # Init new repo
                target_path.mkdir(parents=True, exist_ok=True)
                subprocess.run(["git", "init"], cwd=target_path, capture_output=True)
                subprocess.run(
                    ["git", "remote", "add", "origin", repo_url],
                    cwd=target_path,
                    capture_output=True,
                )
        else:
            # Update remote URL (token might have changed)
            subprocess.run(
                ["git", "remote", "set-url", "origin", repo_url],
                cwd=target_path,
                capture_output=True,
            )
            # Pull latest to avoid conflicts
            subprocess.run(
                ["git", "pull", "--rebase"],
                cwd=target_path,
                capture_output=True,
            )

        # Configure git
        subprocess.run(
            ["git", "config", "user.email", gh_email],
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

        progress.update(task, description="Checking already synced commits...")

        synced = get_synced_hashes(target_path, instance_name)

        progress.update(task, description="Creating commits...")

        commit_count = 0
        skipped = 0

        for date_str in sorted(contributions.keys()):
            for i, info in enumerate(contributions[date_str]):
                # Check if already synced using "repo_hash:commit_hash" as key
                sync_key = f"{info.repo_hash}:{info.commit_hash}"
                if sync_key in synced:
                    skipped += 1
                    continue

                # Format: sync(instance): repo_hash commit_hash
                commit_msg = f"sync({instance_name}): {info.repo_hash} {info.commit_hash}"
                commit_date = info.commit_datetime

                env = os.environ.copy()
                env["GIT_AUTHOR_DATE"] = commit_date
                env["GIT_COMMITTER_DATE"] = commit_date

                if not dry_run:
                    subprocess.run(
                        ["git", "commit", "--allow-empty", "-m", commit_msg],
                        cwd=target_path,
                        env=env,
                        capture_output=True,
                    )

                commit_count += 1

            progress.update(task, description=f"Creating commits... {date_str}")

        if skipped > 0:
            console.print(f"Skipped [yellow]{skipped}[/yellow] already synced commits")

        if dry_run:
            console.print(f"[yellow]Dry run: Would create {commit_count} commits[/yellow]")
            return commit_count

        if commit_count == 0:
            console.print("[yellow]No new commits to push.[/yellow]")
            return 0

        # Push
        progress.update(task, description="Pushing to github.com...")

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

        if result.returncode != 0:
            console.print(f"[red]Push failed: {result.stderr}[/red]")
            raise typer.Exit(1)

    return commit_count


# ------------------------------------------------------------------------------
# CLI Commands: Setup
# ------------------------------------------------------------------------------


@app.command()
def setup():
    """Configure github.com credentials and git identity."""
    console.print("[bold]GitHub Contribution Sync Setup[/bold]\n")

    config = load_config()

    console.print("[cyan]Instance Configuration[/cyan]")

    instance_name = typer.prompt(
        "Instance name (e.g. company name, used in commit messages)",
        default=config.get("instance_name", ""),
    )

    console.print("\n[cyan]Git Identity (used to filter commits)[/cyan]")

    git_email = typer.prompt(
        "Your Git email (as used in GHE commits)",
        default=config.get("git_email", ""),
    )

    console.print("\n[cyan]GHE SSH Key (optional, for private repos)[/cyan]")

    ssh_key = typer.prompt(
        "Path to SSH key for GHE (leave empty to use default)",
        default=config.get("ssh_key", ""),
    )

    console.print("\n[cyan]GitHub.com Configuration[/cyan]")

    gh_email = typer.prompt(
        "Your GitHub.com email (must be verified in your account)",
        default=config.get("gh_email", ""),
    )

    gh_token = typer.prompt(
        "GitHub.com Personal Access Token (needs repo scope)",
        default=config.get("gh_token", ""),
        hide_input=True,
    )

    target_repo = typer.prompt(
        "Target repo for sync commits (e.g. username/contrib-sync)",
        default=config.get("target_repo", ""),
    )

    config.update(
        {
            "instance_name": instance_name,
            "git_email": git_email,
            "ssh_key": ssh_key if ssh_key else None,
            "gh_email": gh_email,
            "gh_token": gh_token,
            "target_repo": target_repo,
            "repos": config.get("repos", []),
        }
    )

    save_config(config)
    console.print("\n[green]✓ Configuration saved![/green]")
    console.print(f"  Config: {CONFIG_FILE}")
    console.print("\nNext: Add repos with [cyan]gh-contrib-sync repo add <url>[/cyan]")


# ------------------------------------------------------------------------------
# CLI Commands: Repo Management
# ------------------------------------------------------------------------------


@repo_app.command("add")
def repo_add(
    url: str = typer.Argument(..., help="Git repo URL (SSH or HTTPS)"),
):
    """Add a repository to track."""
    config = load_config()

    if url in config.get("repos", []):
        console.print(f"[yellow]Repo already tracked: {url}[/yellow]")
        return

    repo_path = get_repo_local_path(url)
    console.print(f"Cloning {url}...")
    console.print(f"  → {repo_path}")

    # Clone with error output
    result = subprocess.run(
        ["git", "clone", "--bare", url, str(repo_path)],
        capture_output=True,
        text=True,
        env=get_git_env(),
    )

    if result.returncode != 0:
        console.print("[red]Clone failed:[/red]")
        console.print(result.stderr)
        raise typer.Exit(1)

    config.setdefault("repos", []).append(url)
    save_config(config)

    # Show the repo hash for reference
    instance_name = config.get("instance_name", "")
    if instance_name:
        repo_hash = get_repo_hash(url, instance_name)
        console.print(f"[green]✓ Added: {url}[/green]")
        console.print(f"  Repo hash: [cyan]{repo_hash}[/cyan]")
    else:
        console.print(f"[green]✓ Added: {url}[/green]")


@repo_app.command("remove")
def repo_remove(
    url: str = typer.Argument(..., help="Git repo URL to remove"),
):
    """Remove a repository from tracking."""
    config = load_config()

    if url not in config.get("repos", []):
        console.print(f"[yellow]Repo not tracked: {url}[/yellow]")
        return

    config["repos"].remove(url)
    save_config(config)

    # Optionally remove local clone
    repo_path = get_repo_local_path(url)
    if repo_path.exists():
        shutil.rmtree(repo_path)

    console.print(f"[green]✓ Removed: {url}[/green]")


@repo_app.command("list")
def repo_list():
    """List tracked repositories."""
    config = load_config()
    repos = config.get("repos", [])
    instance_name = config.get("instance_name", "")

    if not repos:
        console.print("[yellow]No repos tracked. Add with:[/yellow]")
        console.print("  gh-contrib-sync repo add <url>")
        return

    table = Table(title="Tracked Repositories")
    table.add_column("#", style="dim")
    table.add_column("URL")
    table.add_column("Hash", style="cyan")
    table.add_column("Local", style="dim")

    for i, url in enumerate(repos, 1):
        repo_path = get_repo_local_path(url)
        exists = "✓" if repo_path.exists() else "✗"
        repo_hash = get_repo_hash(url, instance_name) if instance_name else "-"
        table.add_row(str(i), url, repo_hash, exists)

    console.print(table)


# ------------------------------------------------------------------------------
# CLI Commands: Sync
# ------------------------------------------------------------------------------


@app.command()
def pull():
    """Pull latest changes for all tracked repos."""
    config = get_config_or_exit()
    repos = config.get("repos", [])

    if not repos:
        console.print("[yellow]No repos tracked.[/yellow]")
        return

    console.print(f"Updating {len(repos)} repos...\n")

    for url in repos:
        repo_path = get_repo_local_path(url)
        success, error = clone_or_pull_repo(url, repo_path)

        if success:
            console.print(f"[green]✓[/green] {url}")
        else:
            console.print(f"[red]✗[/red] {url}")
            if error:
                console.print(f"  {error}")

    console.print("\n[green]Done![/green]")


@app.command()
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
    config = get_config_or_exit()
    repos = config.get("repos", [])

    if not repos:
        console.print("[red]No repos tracked. Add repos first.[/red]")
        raise typer.Exit(1)

    try:
        until_date = datetime.strptime(until, "%Y-%m-%d")
    except ValueError:
        console.print("[red]Invalid date format. Use YYYY-MM-DD[/red]")
        raise typer.Exit(1)

    today = datetime.now()

    console.print(f"[bold]Backfilling from {until} to {today.date()}[/bold]\n")

    # Pull all repos first
    console.print("Updating repos...")
    for url in repos:
        repo_path = get_repo_local_path(url)
        success, error = clone_or_pull_repo(url, repo_path)
        if not success and error:
            console.print(f"[yellow]Warning: {url}: {error}[/yellow]")

    # Scan all repos
    all_contributions: dict[str, list[CommitInfo]] = {}

    console.print(
        f"\nScanning {len(repos)} repos for commits by {config['git_email']}..."
    )

    for url in repos:
        repo_path = get_repo_local_path(url)
        contributions = scan_repo_commits(
            repo_path=repo_path,
            repo_url=url,
            author_email=config["git_email"],
            instance_name=config["instance_name"],
            since=until_date,
            until=today,
        )

        # Merge contributions
        for date, infos in contributions.items():
            all_contributions.setdefault(date, []).extend(infos)

    total_commits = sum(len(infos) for infos in all_contributions.values())

    console.print(f"Found [cyan]{len(all_contributions)}[/cyan] days with contributions")
    console.print(f"Total commits: [cyan]{total_commits}[/cyan]\n")

    if not all_contributions:
        return

    # Preview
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

    # Create commits
    commit_count = create_dummy_commits(
        contributions=all_contributions,
        target_repo=config["target_repo"],
        gh_email=config["gh_email"],
        gh_token=config["gh_token"],
        instance_name=config["instance_name"],
        dry_run=dry_run,
    )

    if not dry_run:
        state = load_state()
        state["last_sync"] = today.isoformat()
        save_state(state)

        console.print(f"\n[green]✓ Created {commit_count} commits![/green]")


@app.command()
def sync(
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        "-n",
        help="Show what would be done without making changes",
    ),
):
    """Sync contributions since last sync."""
    config = get_config_or_exit()
    state = load_state()
    repos = config.get("repos", [])

    if not repos:
        console.print("[red]No repos tracked. Add repos first.[/red]")
        raise typer.Exit(1)

    if "last_sync" not in state:
        console.print("[yellow]No previous sync. Run 'backfill' first.[/yellow]")
        raise typer.Exit(1)

    last_sync = datetime.fromisoformat(state["last_sync"])
    today = datetime.now()

    console.print(f"[bold]Syncing since {last_sync.date()}[/bold]\n")

    # Pull all repos
    console.print("Updating repos...")
    for url in repos:
        repo_path = get_repo_local_path(url)
        success, error = clone_or_pull_repo(url, repo_path)
        if not success and error:
            console.print(f"[yellow]Warning: {url}: {error}[/yellow]")

    # Scan all repos
    all_contributions: dict[str, list[CommitInfo]] = {}

    for url in repos:
        repo_path = get_repo_local_path(url)
        contributions = scan_repo_commits(
            repo_path=repo_path,
            repo_url=url,
            author_email=config["git_email"],
            instance_name=config["instance_name"],
            since=last_sync,
            until=today,
        )

        for date, infos in contributions.items():
            all_contributions.setdefault(date, []).extend(infos)

    total_commits = sum(len(infos) for infos in all_contributions.values())

    console.print(f"Found [cyan]{total_commits}[/cyan] new commits\n")

    if not all_contributions:
        console.print("Nothing to sync.")
        return

    # Create commits
    commit_count = create_dummy_commits(
        contributions=all_contributions,
        target_repo=config["target_repo"],
        gh_email=config["gh_email"],
        gh_token=config["gh_token"],
        instance_name=config["instance_name"],
        dry_run=dry_run,
    )

    if not dry_run:
        state["last_sync"] = today.isoformat()
        save_state(state)

        console.print(f"\n[green]✓ Created {commit_count} commits![/green]")


@app.command()
def status():
    """Show current configuration and sync status."""
    config = load_config()
    state = load_state()

    console.print("[bold]Configuration[/bold]")

    table = Table(show_header=False)
    table.add_column("Key", style="cyan")
    table.add_column("Value")

    table.add_row("Instance Name", config.get("instance_name") or "[red]not set[/red]")
    table.add_row("Git Email", config.get("git_email") or "[red]not set[/red]")
    table.add_row("SSH Key", config.get("ssh_key") or "[dim]default[/dim]")
    table.add_row("GitHub Email", config.get("gh_email") or "[red]not set[/red]")
    table.add_row("GitHub Token", "***" if config.get("gh_token") else "[red]not set[/red]")
    table.add_row("Target Repo", config.get("target_repo") or "[red]not set[/red]")
    table.add_row("Tracked Repos", str(len(config.get("repos", []))))

    console.print(table)

    console.print("\n[bold]Sync State[/bold]")

    if state.get("last_sync"):
        console.print(f"Last sync: [cyan]{state['last_sync']}[/cyan]")
    else:
        console.print("No sync performed yet")

    console.print(f"\nConfig dir: [dim]{CONFIG_DIR}[/dim]")


@app.command()
def backref(
    repo_hash: str = typer.Argument(..., help="Anonymized repo hash (e.g. de2fba96)"),
    commit_hash: str = typer.Argument(..., help="Anonymized commit hash (e.g. f78ae7a7)"),
):
    """
    Reverse lookup: find original repo and commit from anonymized hashes.

    Example: gh-contrib-sync backref de2fba96 f78ae7a7
    """
    config = get_config_or_exit()
    repos = config.get("repos", [])
    instance_name = config["instance_name"]

    if not repos:
        console.print("[red]No repos tracked.[/red]")
        raise typer.Exit(1)

    console.print(f"Searching for repo=[cyan]{repo_hash}[/cyan] commit=[cyan]{commit_hash}[/cyan]...\n")

    # First: find matching repo
    found_repo = None
    for url in repos:
        if get_repo_hash(url, instance_name) == repo_hash:
            found_repo = url
            break

    if not found_repo:
        console.print(f"[red]No repo found matching hash: {repo_hash}[/red]")
        console.print("\nTracked repos and their hashes:")
        for url in repos:
            h = get_repo_hash(url, instance_name)
            console.print(f"  {h} → {url}")
        raise typer.Exit(1)

    console.print(f"[green]✓ Repo found:[/green] {found_repo}\n")

    # Second: search for commit in that repo
    repo_path = get_repo_local_path(found_repo)

    if not repo_path.exists():
        console.print(f"[red]Repo not cloned locally. Run 'pull' first.[/red]")
        raise typer.Exit(1)

    console.print("Searching commits (this may take a moment)...")

    # Get all commits from the repo
    result = subprocess.run(
        ["git", "log", "--all", "--format=%H"],
        cwd=repo_path,
        capture_output=True,
        text=True,
        env=get_git_env(),
    )

    if result.returncode != 0:
        console.print(f"[red]Failed to read git log[/red]")
        raise typer.Exit(1)

    found_commit = None
    commits_checked = 0

    for line in result.stdout.strip().split("\n"):
        if line:
            commits_checked += 1
            if get_commit_hash(line, instance_name) == commit_hash:
                found_commit = line
                break

    if not found_commit:
        console.print(f"\n[red]No commit found matching hash: {commit_hash}[/red]")
        console.print(f"  Checked {commits_checked} commits in repo")
        raise typer.Exit(1)

    # Get commit details
    result = subprocess.run(
        ["git", "log", "-1", "--format=%H%n%h%n%s%n%an%n%ae%n%ad", "--date=short", found_commit],
        cwd=repo_path,
        capture_output=True,
        text=True,
        env=get_git_env(),
    )

    if result.returncode == 0:
        lines = result.stdout.strip().split("\n")
        if len(lines) >= 6:
            full_hash, short_hash, subject, author_name, author_email, date = lines[:6]

            console.print(f"\n[green]✓ Commit found![/green]\n")

            table = Table(show_header=False)
            table.add_column("Key", style="cyan")
            table.add_column("Value")

            table.add_row("Repo", found_repo)
            table.add_row("Commit", full_hash)
            table.add_row("Short", short_hash)
            table.add_row("Date", date)
            table.add_row("Author", f"{author_name} <{author_email}>")
            table.add_row("Subject", subject)

            console.print(table)
        else:
            console.print(f"\n[green]✓ Commit found:[/green] {found_commit}")
    else:
        console.print(f"\n[green]✓ Commit found:[/green] {found_commit}")


@app.command()
def reset(
    force: bool = typer.Option(
        False,
        "--force",
        "-f",
        help="Skip confirmation prompt",
    ),
):
    """Reset sync state and target repo (keeps tracked repos and config)."""
    if not force:
        if not typer.confirm(
            "This will delete the target repo and reset sync state. Continue?"
        ):
            raise typer.Abort()

    # Delete target repo
    target_path = CONFIG_DIR / "target-repo"
    if target_path.exists():
        shutil.rmtree(target_path)
        console.print("[green]✓[/green] Deleted target repo")

    # Reset state
    if STATE_FILE.exists():
        STATE_FILE.unlink()
        console.print("[green]✓[/green] Reset sync state")

    console.print("\nYou can now run [cyan]backfill[/cyan] again.")


if __name__ == "__main__":
    app()