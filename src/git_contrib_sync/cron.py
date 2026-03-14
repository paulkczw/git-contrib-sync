#!/usr/bin/env python3
"""
Cron-like sync daemon for git-contrib-sync.
Runs sync at regular intervals based on real time, not sleep duration.
"""
import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta

from .config import get_default_config_dir

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

# State file to track last sync time (persists across restarts)
STATE_DIR = get_default_config_dir()
CRON_STATE_FILE = STATE_DIR / "cron_state.txt"


def format_duration(seconds: int) -> str:
    """Format seconds as human readable duration."""
    hours, remainder = divmod(abs(int(seconds)), 3600)
    minutes, secs = divmod(remainder, 60)

    parts = []
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if secs or not parts:
        parts.append(f"{secs}s")

    return " ".join(parts)


def get_last_sync_time() -> datetime | None:
    """Get last sync time from state file."""
    try:
        if CRON_STATE_FILE.exists():
            timestamp = float(CRON_STATE_FILE.read_text().strip())
            return datetime.fromtimestamp(timestamp)
    except (ValueError, OSError) as e:
        logger.warning(f"Could not read last sync time: {e}")
    return None


def save_last_sync_time(dt: datetime) -> None:
    """Save sync time to state file."""
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        CRON_STATE_FILE.write_text(str(dt.timestamp()))
    except OSError as e:
        logger.warning(f"Could not save sync time: {e}")


def get_next_sync_time(interval: int) -> datetime:
    """
    Calculate next sync time based on fixed intervals from midnight.
    E.g., interval=7200 (2h) -> syncs at 00:00, 02:00, 04:00, 06:00, ...
    """
    now = datetime.now()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)

    # Find next slot
    seconds_since_midnight = (now - midnight).total_seconds()
    slots_passed = int(seconds_since_midnight // interval)
    next_slot = midnight + timedelta(seconds=(slots_passed + 1) * interval)

    return next_slot


def should_sync_now(interval: int) -> tuple[bool, str]:
    """
    Determine if we should sync now.
    Returns (should_sync, reason)
    """
    last_sync = get_last_sync_time()
    now = datetime.now()

    if last_sync is None:
        return True, "No previous sync recorded"

    time_since_last = (now - last_sync).total_seconds()

    if time_since_last >= interval:
        return True, f"Last sync was {format_duration(time_since_last)} ago (>= {format_duration(interval)})"

    return False, f"Last sync was {format_duration(time_since_last)} ago"


def run_sync() -> bool:
    """Run the sync command. Returns True on success."""
    logger.info("Starting sync...")
    start_time = time.time()

    try:
        # First, scan for new commits and add to queue
        result = subprocess.run(
            [sys.executable, "-m", "git_contrib_sync", "sync"],
            capture_output=False,
            text=True,
        )

        if result.returncode != 0:
            logger.error(f"Sync failed with exit code {result.returncode}")
            return False

        # Then process the queue
        result = subprocess.run(
            [sys.executable, "-m", "git_contrib_sync", "queue", "process"],
            capture_output=False,
            text=True,
        )

        duration = time.time() - start_time

        if result.returncode == 0:
            logger.info(f"Queue processed successfully in {format_duration(int(duration))}")
            save_last_sync_time(datetime.now())
            return True
        else:
            logger.error(f"Queue process failed with exit code {result.returncode}")
            return False

    except Exception as e:
        logger.exception(f"Sync failed with exception: {e}")
        return False


def main():
    # Get interval from environment (default: 3 hours)
    interval = int(os.environ.get("SYNC_INTERVAL", 7200))

    logger.info("=" * 60)
    logger.info("git-contrib-sync cron daemon started")
    logger.info(f"Sync interval: {interval}s ({format_duration(interval)})")
    logger.info(f"State file: {CRON_STATE_FILE}")
    logger.info("=" * 60)

    # Check last sync time
    last_sync = get_last_sync_time()
    if last_sync:
        logger.info(f"Last sync: {last_sync.strftime('%Y-%m-%d %H:%M:%S')}")
    else:
        logger.info("No previous sync recorded")

    # Stats
    run_count = 0
    success_count = 0
    fail_count = 0

    while True:
        try:
            # Check if sync is needed
            should_sync, reason = should_sync_now(interval)

            if should_sync:
                run_count += 1
                logger.info("-" * 40)
                logger.info(f"Run #{run_count} - {reason}")

                if run_sync():
                    success_count += 1
                else:
                    fail_count += 1

                logger.info(f"Stats: {success_count} successful, {fail_count} failed")

            # Calculate time until next sync
            next_sync = get_next_sync_time(interval)
            now = datetime.now()
            sleep_seconds = (next_sync - now).total_seconds()

            # Ensure we don't sleep negative or too short
            if sleep_seconds < 60:
                sleep_seconds = 60

            logger.info(f"Next sync at {next_sync.strftime('%Y-%m-%d %H:%M:%S')} (in {format_duration(int(sleep_seconds))})")

            # Sleep in smaller chunks to be more responsive to shutdown
            sleep_until = time.time() + sleep_seconds
            while time.time() < sleep_until:
                remaining = sleep_until - time.time()
                time.sleep(min(remaining, 60))  # Wake every minute max

        except KeyboardInterrupt:
            logger.info("Received interrupt, shutting down...")
            break

    logger.info("Cron daemon stopped")


if __name__ == "__main__":
    main()