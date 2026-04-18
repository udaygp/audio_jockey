"""
main.py — Saratoga Signal Phase 2 Entry Point

Modes:
  python main.py                        # mock data, no Vault, print script
  python main.py --output show.txt      # write script to file
  python main.py --with-vault           # use PostgreSQL Vault (requires DATABASE_URL)
  python main.py --with-audio           # also render audio (requires ELEVENLABS_API_KEY)
"""

from __future__ import annotations

import asyncio
import argparse
import os
from pathlib import Path
from datetime import date

from models import UserProfile, ShowRecord
from orchestrator import run_show


# ══════════════════════════════════════════════════════════════════════════════
# DEMO USER PROFILE
# ══════════════════════════════════════════════════════════════════════════════

DEMO_PROFILE = UserProfile(
    user_id="usr_saratoga_001",
    identity_vector={
        "interests": ["RAG", "B200 GPU", "Dividend Yields"],
        "portfolio": ["VZ", "PG", "IEF"],
        "family": {
            "kids_ages": [6, 2],
            "spouse_high_earner": True,
        },
        "location": "Saratoga, CA",
    },
    persona_config={
        "voice_id": "od84OdVweqzO3t6kKlWT",
        "style": "Witty, Tech-Savvy, Caffeinated",
    },
)


# ══════════════════════════════════════════════════════════════════════════════
# GENERATE SHOW  (called by both CLI and Scheduler)
# ══════════════════════════════════════════════════════════════════════════════

async def generate_show(
    profile: UserProfile,
    vault=None,
) -> ShowRecord:
    """
    Full pipeline: orchestrate → script → audio → persist.
    Returns a ShowRecord (audio_path populated if ELEVENLABS_API_KEY is set).
    """
    final_script = await run_show(profile, vault=vault)

    # Build a minimal ShowRecord to return to the caller (scheduler, CLI, etc.)
    return ShowRecord(
        user_id      = profile.user_id,
        show_date    = date.today().isoformat(),
        timestamp    = profile.show_timestamp,
        final_script = final_script,
        audio_path   = _find_todays_audio(profile.user_id),
    )


def _find_todays_audio(user_id: str) -> str:
    """Try to locate today's stitched .mp3 (written by AudioEngine)."""
    show_id   = date.today().isoformat()
    candidate = Path(f"./shows/show_{show_id}.mp3")
    return str(candidate) if candidate.exists() else ""


# ══════════════════════════════════════════════════════════════════════════════
# CLI ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

async def main(output_path: str | None, with_vault: bool) -> None:
    vault = None

    if with_vault:
        from vault import IdentityVault
        vault = await IdentityVault.connect()
        await vault.migrate()
        # Try to load profile from Vault; fall back to DEMO_PROFILE
        profile = await vault.get_profile(DEMO_PROFILE.user_id) or DEMO_PROFILE
        # Ensure demo profile is seeded if this is the first run
        if profile is DEMO_PROFILE:
            await vault.upsert_profile(DEMO_PROFILE)
            print("  [Vault] Demo profile seeded.")
    else:
        profile = DEMO_PROFILE

    try:
        record = await generate_show(profile, vault=vault)
    finally:
        if vault:
            await vault.close()

    script = record.final_script

    if output_path:
        Path(output_path).write_text(script, encoding="utf-8")
        print(f"\n📄  Script saved → {output_path}")
        if record.audio_path:
            print(f"🎵  Audio saved  → {record.audio_path}")
    else:
        print("\n" + "═" * 72)
        print(script)
        print("═" * 72)
        if record.audio_path:
            print(f"\n🎵  Audio → {record.audio_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Saratoga Signal — Personal RJ Platform")
    parser.add_argument("--output",     metavar="FILE", help="Write script to file")
    parser.add_argument("--with-vault", action="store_true", help="Use PostgreSQL Identity Vault")
    args = parser.parse_args()
    asyncio.run(main(output_path=args.output, with_vault=args.with_vault))
