# git-contrib-sync

Sync contribution stats from any git host to github.com by scanning local repo clones and creating dummy commits with historical dates.

Works with Codeberg, self-hosted Gitea/Forgejo, GitLab, Bitbucket, GitHub instances, or any other git server.

## Features

- **Platform-agnostic**: Track repos from any git host (SSH or HTTPS)
- **Repo-based**: No API dependency — uses `git log` directly
- **Bare clones**: Minimal disk usage (no working directory)
- **Docker support**: Run containerized with persistent volumes
- **Incremental sync**: Only syncs new commits since last run
- **Deduplicated**: Won't create duplicate commits on re-run
- **Anonymized**: Repo URLs and commit hashes are hashed for privacy
- **Backref**: Reverse lookup to find original commits from hashes

## Commit Format

```
sync(instance): repo_hash commit_hash
sync(codeberg): a1b2c3d4 e5f6g7h8
```

## Quick Start

### Option 1: Local Python (Poetry)

```bash
# Install
poetry install

# Setup
poetry run git-contrib-sync setup

# Add repos (any git host)
poetry run git-contrib-sync repo add git@codeberg.org:user/repo.git
poetry run git-contrib-sync repo add https://gitlab.example.com/org/repo.git
poetry run git-contrib-sync repo add git@bitbucket.org:user/repo.git

# Backfill history
poetry run git-contrib-sync backfill --until 2022-01-01

# Daily sync
poetry run git-contrib-sync sync
```

### Option 2: Docker

```bash
# Build
docker compose build

# Setup (interactive)
docker compose run --rm cli setup

# Add repos
docker compose run --rm cli repo add git@codeberg.org:user/repo.git

# Backfill
docker compose run --rm cli backfill --until 2022-01-01

# Sync
docker compose run --rm cli sync
```

## Commands

| Command                             | Description |
|-------------------------------------|-------------|
| `setup`                             | Configure instance name, emails, tokens |
| `status`                            | Show config and sync state |
| `repo add <url>`                    | Add a repo to track |
| `repo remove <url>`                 | Remove a repo from tracking |
| `repo list`                         | List all tracked repos with hashes |
| `pull`                              | Update all tracked repos (fetch) |
| `backfill -u <date>`                | Sync history from DATE to today |
| `sync`                              | Incremental sync since last run |
| `backref <repo_hash> <commit_hash>` | Reverse lookup original commit |
| `reset`                             | Reset sync state and target repo |

## Configuration

### Required Config

| Field | Description |
|-------|-------------|
| `instance_name` | Name for this sync instance (e.g. `codeberg`, `work-gitlab`) |
| `git_email` | Your email on the source git host (for commit filtering) |
| `gh_email` | Your GitHub.com email (must be verified!) |
| `gh_token` | GitHub.com PAT with `repo` scope |
| `target_repo` | Target repo (e.g. `username/contrib-sync`) |

### Optional Config

| Field | Description |
|-------|-------------|
| `ssh_key` | Path to SSH key for private repos |

### Config Files

```
~/.config/git-contrib-sync/
├── config.json     # Credentials, repo list
├── state.json      # Last sync timestamp
├── repos/          # Bare clones of tracked repos
└── target-repo/    # Clone of github.com target
```

## Docker Configuration

### Basic Usage

```bash
# Any command
docker compose run --rm cli <command> [args]

# Examples
docker compose run --rm cli setup
docker compose run --rm cli repo add git@codeberg.org:user/repo.git
docker compose run --rm cli repo add git@gitea.example.com:org/repo.git
docker compose run --rm cli backfill --until 2022-01-01
docker compose run --rm cli sync
docker compose run --rm cli backref a1b2c3d4 e5f6g7h8
```

### SSH Key Configuration

**Option A: Mount SSH key file**

```yaml
# docker-compose.yml
services:
  cli:
    volumes:
      - ./data:/data
      - ~/.ssh/id_ed25519:/root/.ssh/id_rsa:ro
```

**Option B: Environment variable**

```bash
export SSH_PRIVATE_KEY="$(cat ~/.ssh/id_ed25519)"
docker compose run --rm cli repo add git@codeberg.org:user/repo.git
```

**Option C: .env file**

```env
# .env
SSH_PRIVATE_KEY=-----BEGIN OPENSSH PRIVATE KEY-----
...
-----END OPENSSH PRIVATE KEY-----
```

### Custom CA Certificate (for self-signed certs)

```bash
# Place your CA cert in data directory
cp my-ca.crt ./data/ca-certificates/my-ca.crt

# It will be installed automatically on container start
```

### Timezone

```bash
# .env or environment
TZ=Europe/Berlin
```

### Auto-Sync Daemon

```bash
# Start daily sync daemon
docker compose --profile daemon up -d cron

# Custom interval (in seconds)
SYNC_INTERVAL=7200 docker compose --profile daemon up -d cron

# View logs
docker compose logs -f cron

# Stop
docker compose --profile daemon down
```

## Reverse Lookup (backref)

Find the original repo and commit from anonymized hashes:

```bash
# From commit message: sync(codeberg): de2fba96 f78ae7a7
git-contrib-sync backref de2fba96 f78ae7a7

# Output:
# ✓ Repo found: git@codeberg.org:user/project.git
# ✓ Commit found!
#
# ┃ Repo    ┃ git@codeberg.org:user/project.git        ┃
# ┃ Commit  ┃ 52753c18721144736c1901853b221251abe4782d ┃
# ┃ Date    ┃ 2025-12-15                               ┃
# ┃ Author  ┃ Paul <paul@example.com>                  ┃
# ┃ Subject ┃ feat: add wheel spinner component        ┃
```

## How It Works

1. **Track repos**: Add repo URLs from any git host
2. **Bare clones**: Repos are cloned as bare repos (history only)
3. **Scan history**: `git log --author=<your-email>` finds your commits
4. **Anonymize**: Repo URLs and commit hashes are SHA256-hashed
5. **Create dummy commits**: Empty commits with original dates
6. **Deduplicate**: Checks existing commits to avoid duplicates
7. **Push**: Force-push to your github.com target repo

## Notes

- Target repo should be **private**
- Uses bare clones (`--bare`) to save disk space
- Commits use your verified github.com email
- Works with SSH or HTTPS URLs for any git host
- Hashes are salted with instance name for privacy
- You can run multiple instances (one per git host) with different `instance_name` values
