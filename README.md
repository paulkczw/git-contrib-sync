# gh-contrib-sync

Sync GitHub Enterprise contribution stats to github.com by scanning local git repos and creating dummy commits with historical dates.

## Features

- **Repo-based**: Track specific GHE repos, not API-dependent
- **Local scanning**: Uses `git log` - works with any git server
- **Bare clones**: Minimal disk usage (no working directory)
- **Docker support**: Run containerized with persistent volumes
- **Incremental sync**: Only syncs new commits since last run
- **Deduplicated**: Won't create duplicate commits on re-run
- **Anonymized**: Repo URLs and commit hashes are hashed for privacy
- **Backref**: Reverse lookup to find original commits from hashes

## Commit Format

```
sync(instance): repo_hash commit_hash
sync(mycompany): a1b2c3d4 e5f6g7h8
```

## Quick Start

### Option 1: Local Python (Poetry)

```bash
# Install
poetry install

# Setup
poetry run gh-contrib-sync setup

# Add repos
poetry run gh-contrib-sync repo add git@github.company.local:org/repo.git

# Backfill history
poetry run gh-contrib-sync backfill --until 2022-01-01

# Daily sync
poetry run gh-contrib-sync sync
```

### Option 2: Docker

```bash
# Build
docker compose build

# Setup (interactive)
docker compose run --rm cli setup

# Add repos
docker compose run --rm cli repo add git@github.company.local:org/repo.git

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
| `repo add <url>`                    | Add a GHE repo to track |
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
| `instance_name` | Name for this sync instance (e.g. company name) |
| `git_email` | Your email in GHE commits (for filtering) |
| `gh_email` | Your GitHub.com email (must be verified!) |
| `gh_token` | GitHub.com PAT with `repo` scope |
| `target_repo` | Target repo (e.g. `username/contrib-sync`) |

### Optional Config

| Field | Description |
|-------|-------------|
| `ssh_key` | Path to SSH key for GHE access |

### Config Files

```
~/.config/gh-contrib-sync/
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
docker compose run --rm cli repo add git@ghe.local:org/repo.git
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
      - ~/.ssh/ghe_automation:/root/.ssh/id_rsa:ro
```

**Option B: Environment variable**

```bash
export SSH_PRIVATE_KEY="$(cat ~/.ssh/ghe_automation)"
docker compose run --rm cli repo add git@ghe.local:org/repo.git
```

**Option C: .env file**

```env
# .env
SSH_PRIVATE_KEY=-----BEGIN OPENSSH PRIVATE KEY-----
...
-----END OPENSSH PRIVATE KEY-----
GHE_HOST=github.mycompany.local
```

### Custom CA Certificate (for self-signed GHE)

```bash
# Place your CA cert in data directory
cp ghe-ca.crt ./data/ca-certificates/ghe-ca.crt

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
SYNC_INTERVAL=10800 docker compose --profile daemon up -d cron

# View logs
docker compose logs -f cron

# Stop
docker compose --profile daemon down
```

## Reverse Lookup (backref)

Find the original repo and commit from anonymized hashes:

```bash
# From commit message: sync(mycompany): de2fba96 f78ae7a7
gh-contrib-sync backref de2fba96 f78ae7a7

# Output:
# ✓ Repo found: git@github.local:team/project.git
# ✓ Commit found!
# 
# ┃ Repo    ┃ git@github.local:team/project.git        ┃
# ┃ Commit  ┃ 52753c18721144736c1901853b221251abe4782d ┃
# ┃ Date    ┃ 2025-12-15                               ┃
# ┃ Author  ┃ Paul <paul@company.com>                  ┃
# ┃ Subject ┃ feat: add wheel spinner component        ┃
```

## Automation

### Systemd Timer (local)

```ini
# ~/.config/systemd/user/gh-contrib-sync.service
[Unit]
Description=GitHub Contribution Sync

[Service]
Type=oneshot
ExecStart=%h/.local/bin/gh-contrib-sync sync
```

```ini
# ~/.config/systemd/user/gh-contrib-sync.timer
[Unit]
Description=Daily GitHub Contribution Sync

[Timer]
OnCalendar=*-*-* 20:00:00
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
systemctl --user enable --now gh-contrib-sync.timer
```

### Cron (with Docker)

```bash
# crontab -e
0 20 * * * cd /path/to/gh-contrib-sync && docker compose run --rm cli sync
```

## How It Works

1. **Track repos**: You add GHE repo URLs to track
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
- Multiple repos' commits are merged per day
- Works with SSH or HTTPS URLs
- Hashes are salted with instance name for privacy