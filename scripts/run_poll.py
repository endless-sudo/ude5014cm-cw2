"""
scripts/run_poll.py — Boot-safe, lock-screen-safe poll cycle runner.
UDE5014CM CW2 | Protocol v4 | Commit 604c45a

Waits for Oracle 23ai Free (localhost:1521) to accept connections if called
shortly after system boot, then executes run_poll_cycle() and logs to
outputs/scheduler.log.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

LOG_DIR = PROJECT_ROOT / "outputs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "scheduler.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("run_poll")


def wait_for_oracle(max_wait_seconds: int = 300, interval_seconds: int = 10) -> bool:
    """Wait until Oracle 23ai Free responds to health_check()."""
    from app.db import health_check

    deadline = time.monotonic() + max_wait_seconds
    attempt = 0
    while True:
        attempt += 1
        if health_check():
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            log.error("Oracle not reachable after %ds (attempt %d).", max_wait_seconds, attempt)
            return False
        sleep_for = min(interval_seconds, max(1, int(remaining)))
        log.warning("Oracle not ready yet (attempt %d) — retrying in %ds...", attempt, sleep_for)
        time.sleep(sleep_for)


def main() -> int:
    boot_wait = "--wait-boot" in sys.argv
    max_wait = 360 if boot_wait else 60
    log.info("Starting scheduled poll cycle at %s (boot_wait=%s)",
             datetime.now(timezone.utc).isoformat(), boot_wait)

    if not wait_for_oracle(max_wait_seconds=max_wait, interval_seconds=10):
        return 1

    from app.collector import run_poll_cycle
    run_poll_cycle()
    log.info("Scheduled poll cycle finished successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
