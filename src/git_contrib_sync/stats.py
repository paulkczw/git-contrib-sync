"""
Statistics and contribution graph for git-contrib-sync.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from rich.console import Console
from rich.table import Table
from rich.text import Text

if TYPE_CHECKING:
    from .config import Config
    from .git import GitOperations
    from .queue import SyncQueue


@dataclass
class RepoSummary:
    """Summary of a repository's sync status."""

    url: str
    repo_hash: str
    queued: int
    synced: int


class ContributionGraph:
    """Renders a GitHub-style contribution graph."""

    # Green color levels (from GitHub)
    COLORS = [
        "#161b22",  # 0 contributions (dark gray)
        "#0e4429",  # 1-3 contributions (light green)
        "#006d32",  # 4-9 contributions (medium green)
        "#26a641",  # 10-19 contributions (bright green)
        "#39d353",  # 20+ contributions (brightest green)
    ]

    BLOCK = "\u2588"  # Full block character

    def __init__(self, weeks: int = 52):
        self.weeks = weeks

    def get_color_level(self, count: int) -> int:
        """Get color level (0-4) based on contribution count."""
        if count == 0:
            return 0
        elif count <= 3:
            return 1
        elif count <= 9:
            return 2
        elif count <= 19:
            return 3
        else:
            return 4

    def render(
        self,
        contributions: dict[str, int],
        console: Console | None = None,
    ) -> None:
        """
        Render the contribution graph.

        Args:
            contributions: Dict of {date_str: count}
            console: Rich console to print to
        """
        if console is None:
            console = Console()

        # Calculate date range
        today = datetime.now().date()
        start_date = today - timedelta(days=self.weeks * 7)

        # Adjust to start on Sunday
        start_date = start_date - timedelta(days=start_date.weekday() + 1)
        if start_date.weekday() != 6:  # If not Sunday
            start_date = start_date - timedelta(days=(start_date.weekday() + 1) % 7)

        # Build the grid
        grid: list[list[int]] = [[] for _ in range(7)]  # 7 days per week
        months: list[tuple[int, str]] = []  # (column, month_name)

        current_date = start_date
        col = 0
        last_month = -1

        while current_date <= today:
            day_of_week = (current_date.weekday() + 1) % 7  # Sunday = 0
            date_str = current_date.strftime("%Y-%m-%d")
            count = contributions.get(date_str, 0)
            level = self.get_color_level(count)

            grid[day_of_week].append(level)

            # Track month changes
            if current_date.month != last_month:
                months.append((col, current_date.strftime("%b")))
                last_month = current_date.month

            if day_of_week == 6:  # End of week (Saturday)
                col += 1

            current_date += timedelta(days=1)

        # Render month header
        month_line = Text("     ")  # Padding for day labels
        prev_col = 0
        for col_idx, month_name in months:
            spaces = col_idx - prev_col
            month_line.append(" " * spaces)
            month_line.append(month_name)
            prev_col = col_idx + len(month_name)

        console.print(month_line)

        # Render grid
        day_labels = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]

        for day_idx, row in enumerate(grid):
            line = Text()

            # Day label (only Mon, Wed, Fri)
            if day_idx in [1, 3, 5]:
                line.append(f"{day_labels[day_idx]} ")
            else:
                line.append("    ")

            # Contribution blocks
            for level in row:
                color = self.COLORS[level]
                line.append(self.BLOCK, style=color)

            console.print(line)

        # Legend
        console.print()
        legend = Text("     Less ")
        for level in range(5):
            legend.append(self.BLOCK, style=self.COLORS[level])
        legend.append(" More")
        console.print(legend)


class RepoStats:
    """Statistics for repositories and sync status."""

    def __init__(
        self,
        config: "Config",
        queue: "SyncQueue",
        git: "GitOperations",
    ):
        self.config = config
        self.queue = queue
        self.git = git

    def get_repo_summaries(self) -> list[RepoSummary]:
        """Get summary for each tracked repository."""
        summaries = []
        queue_by_repo = self.queue.get_by_repo()

        # Get synced counts from target repo
        synced = self.git.get_synced_hashes(self.config.target_repo_dir)
        synced_by_repo: dict[str, int] = {}
        for key in synced:
            if ":" in key:
                repo_hash = key.split(":")[0]
                synced_by_repo[repo_hash] = synced_by_repo.get(repo_hash, 0) + 1

        for url in self.config.repos:
            repo_hash = self.config.get_repo_hash(url)
            summaries.append(
                RepoSummary(
                    url=url,
                    repo_hash=repo_hash,
                    queued=queue_by_repo.get(repo_hash, 0),
                    synced=synced_by_repo.get(repo_hash, 0),
                )
            )

        return summaries

    def render_repo_table(self, console: Console | None = None) -> None:
        """Render a table of repository statistics."""
        if console is None:
            console = Console()

        summaries = self.get_repo_summaries()

        table = Table(title="Repository Sync Status")
        table.add_column("Repo", style="cyan")
        table.add_column("Hash", style="dim")
        table.add_column("Synced", justify="right", style="green")
        table.add_column("Queued", justify="right", style="yellow")

        total_synced = 0
        total_queued = 0

        for summary in summaries:
            # Shorten URL for display
            display_url = summary.url
            if len(display_url) > 50:
                display_url = "..." + display_url[-47:]

            table.add_row(
                display_url,
                summary.repo_hash,
                str(summary.synced),
                str(summary.queued),
            )
            total_synced += summary.synced
            total_queued += summary.queued

        table.add_row("", "", "", "", style="dim")
        table.add_row(
            "[bold]Total[/bold]",
            "",
            f"[bold]{total_synced}[/bold]",
            f"[bold]{total_queued}[/bold]",
        )

        console.print(table)

    def render_contribution_graph(
        self,
        weeks: int = 52,
        show_queued: bool = True,
        show_synced: bool = True,
        console: Console | None = None,
    ) -> None:
        """Render a contribution graph for queued and synced commits."""
        if console is None:
            console = Console()

        contributions: dict[str, int] = {}

        if show_queued:
            for date, count in self.queue.get_by_date().items():
                contributions[date] = contributions.get(date, 0) + count

        if show_synced:
            for date, count in self.git.get_synced_dates(self.config.target_repo_dir).items():
                contributions[date] = contributions.get(date, 0) + count

        graph = ContributionGraph(weeks=weeks)
        graph.render(contributions, console)
