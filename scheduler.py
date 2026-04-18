"""
scheduler.py — Daily Show Scheduler (Phase 2)

Fires the full show generation pipeline at 07:00 America/Los_Angeles every morning.
Uses APScheduler with an AsyncIO event loop so it plays nicely with the
async orchestrator.

Usage:
    python scheduler.py              # runs forever, blocking
    python scheduler.py --run-now   # fire immediately then keep running
"""

from __future__ import annotations

import asyncio
import argparse
import logging
import os
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
import pytz

from main import generate_show
from vault import IdentityVault

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("saratoga.scheduler")

TIMEZONE      = pytz.timezone("America/Los_Angeles")
SHOW_HOUR     = 7
SHOW_MINUTE   = 0
USER_ID       = os.environ.get("DEFAULT_USER_ID", "usr_saratoga_001")


# ══════════════════════════════════════════════════════════════════════════════
# JOB
# ══════════════════════════════════════════════════════════════════════════════

async def morning_show_job() -> None:
    """
    The scheduled job:
      1. Load user profile from the Identity Vault
      2. Run the full show generation pipeline
      3. Persist the ShowRecord back to the Vault
    """
    log.info("🎙  Morning show job triggered — %s", datetime.now(TIMEZONE).strftime("%A %d %b %Y %H:%M %Z"))

    vault = None
    try:
        vault = await IdentityVault.connect()
        profile = await vault.get_profile(USER_ID)

        if profile is None:
            log.error("User profile '%s' not found in Vault. Aborting.", USER_ID)
            return

        record = await generate_show(profile, vault=vault)
        log.info("✅  Show complete — audio: %s", record.audio_path)

    except Exception as exc:
        log.exception("❌  Show generation failed: %s", exc)
    finally:
        if vault:
            await vault.close()


# ══════════════════════════════════════════════════════════════════════════════
# SCHEDULER SETUP
# ══════════════════════════════════════════════════════════════════════════════

def build_scheduler() -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone=TIMEZONE)
    scheduler.add_job(
        morning_show_job,
        trigger=CronTrigger(
            hour=SHOW_HOUR,
            minute=SHOW_MINUTE,
            timezone=TIMEZONE,
        ),
        id="morning_show",
        name="Saratoga Signal Morning Show",
        replace_existing=True,
        misfire_grace_time=300,   # 5-minute grace window if the process was sleeping
    )
    return scheduler


# ══════════════════════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════════════════════

async def main(run_now: bool = False) -> None:
    scheduler = build_scheduler()
    scheduler.start()

    next_run = scheduler.get_job("morning_show").next_run_time
    log.info("Scheduler started. Next show: %s", next_run.strftime("%Y-%m-%d %H:%M %Z"))

    if run_now:
        log.info("--run-now flag set — firing immediately...")
        await morning_show_job()

    # Keep the event loop alive
    try:
        while True:
            await asyncio.sleep(60)
    except (KeyboardInterrupt, SystemExit):
        log.info("Shutting down scheduler...")
        scheduler.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Saratoga Signal Scheduler")
    parser.add_argument("--run-now", action="store_true", help="Fire a show immediately on startup")
    args = parser.parse_args()
    asyncio.run(main(run_now=args.run_now))
