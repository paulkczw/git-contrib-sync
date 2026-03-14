"""
GitHub API integration for git-contrib-sync.
"""
import httpx
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .config import Config


class GitHubAPI:
    """GitHub API client for checking contributions."""

    GRAPHQL_URL = "https://api.github.com/graphql"
    REST_URL = "https://api.github.com"

    def __init__(self, token: str):
        self.token = token
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github.v3+json",
        }

    def get_commit_info(self, owner: str, repo: str, sha: str) -> dict | None:
        """Get commit info from GitHub REST API."""
        url = f"{self.REST_URL}/repos/{owner}/{repo}/commits/{sha}"

        try:
            with httpx.Client() as client:
                response = client.get(url, headers=self.headers)

                if response.status_code == 200:
                    return response.json()
                elif response.status_code == 404:
                    return None
                else:
                    return None
        except httpx.RequestError:
            return None

    def get_contribution_calendar(
        self,
        username: str,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
    ) -> dict | None:
        """
        Get contribution calendar using GraphQL API.
        Returns contribution data for the specified date range.
        """
        if from_date is None:
            from_date = datetime.now().replace(month=1, day=1)
        if to_date is None:
            to_date = datetime.now()

        query = """
        query($username: String!, $from: DateTime!, $to: DateTime!) {
            user(login: $username) {
                contributionsCollection(from: $from, to: $to) {
                    contributionCalendar {
                        totalContributions
                        weeks {
                            contributionDays {
                                date
                                contributionCount
                            }
                        }
                    }
                    commitContributionsByRepository {
                        repository {
                            nameWithOwner
                        }
                        contributions(first: 100) {
                            nodes {
                                occurredAt
                                commitCount
                            }
                        }
                    }
                }
            }
        }
        """

        variables = {
            "username": username,
            "from": from_date.isoformat(),
            "to": to_date.isoformat(),
        }

        try:
            with httpx.Client() as client:
                response = client.post(
                    self.GRAPHQL_URL,
                    headers=self.headers,
                    json={"query": query, "variables": variables},
                )

                if response.status_code == 200:
                    data = response.json()
                    if "errors" in data:
                        return None
                    return data.get("data", {}).get("user", {}).get("contributionsCollection")
                return None
        except httpx.RequestError:
            return None

    def check_commit_contribution(
        self,
        owner: str,
        repo: str,
        sha: str,
    ) -> dict:
        """
        Check if a specific commit counts as a contribution.

        Returns dict with:
        - found: bool - commit exists in repo
        - author: str - commit author
        - date: str - commit date
        - counted: bool | None - True if counted, False if not, None if can't determine
        - reason: str - explanation
        """
        result = {
            "found": False,
            "author": None,
            "date": None,
            "counted": None,
            "reason": "Unknown",
        }

        # Get commit info
        commit_info = self.get_commit_info(owner, repo, sha)

        if not commit_info:
            result["reason"] = "Commit not found in repository"
            return result

        result["found"] = True

        # Extract commit details
        commit = commit_info.get("commit", {})
        author = commit.get("author", {})
        result["author"] = author.get("email", "unknown")
        result["date"] = author.get("date", "unknown")

        # Check author association
        author_info = commit_info.get("author")
        if author_info is None:
            result["counted"] = False
            result["reason"] = "Author email not linked to any GitHub account"
            return result

        author_login = author_info.get("login", "")

        # Get contributions for that date
        try:
            commit_date = datetime.fromisoformat(result["date"].replace("Z", "+00:00"))
            contributions = self.get_contribution_calendar(
                author_login,
                from_date=commit_date.replace(hour=0, minute=0, second=0),
                to_date=commit_date.replace(hour=23, minute=59, second=59),
            )

            if contributions:
                calendar = contributions.get("contributionCalendar", {})
                weeks = calendar.get("weeks", [])

                date_str = commit_date.strftime("%Y-%m-%d")
                for week in weeks:
                    for day in week.get("contributionDays", []):
                        if day.get("date") == date_str:
                            count = day.get("contributionCount", 0)
                            if count > 0:
                                result["counted"] = True
                                result["reason"] = f"Date has {count} contribution(s)"
                            else:
                                result["counted"] = False
                                result["reason"] = "No contributions on this date"
                            return result

                result["counted"] = None
                result["reason"] = "Could not find date in contribution calendar"
            else:
                result["counted"] = None
                result["reason"] = "Could not fetch contribution calendar"

        except (ValueError, KeyError) as e:
            result["counted"] = None
            result["reason"] = f"Error checking contributions: {e}"

        return result

    def get_user_from_email(self, email: str) -> str | None:
        """Try to find GitHub username from email."""
        # GitHub doesn't have a direct API for this
        # We can search commits by author email
        query = f"author-email:{email}"
        url = f"{self.REST_URL}/search/commits"

        try:
            with httpx.Client() as client:
                response = client.get(
                    url,
                    headers={**self.headers, "Accept": "application/vnd.github.cloak-preview+json"},
                    params={"q": query, "per_page": 1},
                )

                if response.status_code == 200:
                    data = response.json()
                    items = data.get("items", [])
                    if items:
                        author = items[0].get("author")
                        if author:
                            return author.get("login")
                return None
        except httpx.RequestError:
            return None
