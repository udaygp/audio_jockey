"""
vault.py — Identity Vault
PostgreSQL-backed store for user profiles and OAuth tokens.
AES-256-GCM encryption for all secrets at rest.
Phase 2 implementation.

Schema (run vault.migrate() once on first deploy):

    CREATE EXTENSION IF NOT EXISTS vector;

    CREATE TABLE users (
        user_id     TEXT PRIMARY KEY,
        profile_enc BYTEA NOT NULL,   -- AES-256-GCM encrypted JSON
        iv          BYTEA NOT NULL,   -- 12-byte GCM nonce
        tag         BYTEA NOT NULL,   -- 16-byte GCM auth tag
        created_at  TIMESTAMPTZ DEFAULT NOW(),
        updated_at  TIMESTAMPTZ DEFAULT NOW()
    );

    CREATE TABLE show_records (
        id              SERIAL PRIMARY KEY,
        user_id         TEXT NOT NULL,
        show_date       DATE NOT NULL,
        timestamp       TIMESTAMPTZ NOT NULL,
        final_script    TEXT,
        audio_path      TEXT,
        filtered_snap   JSONB,        -- for diff logic
        segments_meta   JSONB,        -- [{segment_id, label, start_sec, end_sec, audio_path}]
        UNIQUE(user_id, show_date)
    );
"""

from __future__ import annotations

import json
import os
import asyncio
from datetime import date, datetime
from typing import Optional
from pydantic import BaseModel, Field
# Cryptography
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import secrets

# Async PostgreSQL
import asyncpg

from models import UserProfile, ShowRecord, HotClockSegment


# ══════════════════════════════════════════════════════════════════════════════
# ENCRYPTION HELPERS  (AES-256-GCM)
# ══════════════════════════════════════════════════════════════════════════════

def _get_vault_key() -> bytes:
    """
    32-byte key from VAULT_KEY env var (base64 or hex).
    Generate once with: python -c "import secrets,base64; print(base64.b64encode(secrets.token_bytes(32)).decode())"
    """
    raw = os.environ.get("VAULT_KEY", "")
    if not raw:
        raise EnvironmentError("VAULT_KEY environment variable is not set.")
    import base64
    try:
        key = base64.b64decode(raw)
    except Exception:
        key = bytes.fromhex(raw)
    if len(key) != 32:
        raise ValueError("VAULT_KEY must decode to exactly 32 bytes for AES-256.")
    return key


def encrypt(plaintext: str) -> tuple[bytes, bytes, bytes]:
    """Returns (ciphertext, iv, tag) — store all three."""
    key = _get_vault_key()
    iv  = secrets.token_bytes(12)           # 96-bit nonce for GCM
    aesgcm = AESGCM(key)
    ct_with_tag = aesgcm.encrypt(iv, plaintext.encode(), None)
    # AESGCM appends the 16-byte tag to the ciphertext
    ct  = ct_with_tag[:-16]
    tag = ct_with_tag[-16:]
    return ct, iv, tag


def decrypt(ct: bytes, iv: bytes, tag: bytes) -> str:
    key = _get_vault_key()
    aesgcm = AESGCM(key)
    plaintext = aesgcm.decrypt(iv, ct + tag, None)
    return plaintext.decode()


# ══════════════════════════════════════════════════════════════════════════════
# IDENTITY VAULT
# ══════════════════════════════════════════════════════════════════════════════

class IdentityVault(BaseModel):
    """
    Async interface to the PostgreSQL Identity Vault.

    Usage:
        vault = await IdentityVault.connect()
        profile = await vault.get_profile("usr_saratoga_001")
        await vault.save_show(record)
        await vault.close()
    """

    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    # ── Factory ───────────────────────────────────────────────────────────────

    @classmethod
    async def connect(cls) -> "IdentityVault":
        dsn = os.environ.get(
            "DATABASE_URL",
            "postgresql://localhost/saratoga_signal"
        )
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=5)
        return cls(pool)

    async def close(self) -> None:
        await self._pool.close()

    # ── Schema migration ──────────────────────────────────────────────────────

    async def migrate(self) -> None:
        """Idempotent schema setup. Run once on deploy."""
        async with self._pool.acquire() as conn:
            await conn.execute("""
                CREATE EXTENSION IF NOT EXISTS vector;

                CREATE TABLE IF NOT EXISTS users (
                    user_id     TEXT PRIMARY KEY,
                    profile_enc BYTEA NOT NULL,
                    iv          BYTEA NOT NULL,
                    tag         BYTEA NOT NULL,
                    created_at  TIMESTAMPTZ DEFAULT NOW(),
                    updated_at  TIMESTAMPTZ DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS show_records (
                    id              SERIAL PRIMARY KEY,
                    user_id         TEXT NOT NULL,
                    show_date       DATE NOT NULL,
                    timestamp       TIMESTAMPTZ NOT NULL,
                    final_script    TEXT,
                    audio_path      TEXT,
                    filtered_snap   JSONB,
                    segments_meta   JSONB,
                    UNIQUE(user_id, show_date)
                );
            """)
        print("  [Vault] Schema migration complete.")

    # ── User profile CRUD ─────────────────────────────────────────────────────

    async def upsert_profile(self, profile: UserProfile) -> None:
        payload = json.dumps({
            "user_id":          profile.user_id,
            "identity_vector":  profile.identity_vector,
            "persona_config":   profile.persona_config,
        })
        ct, iv, tag = encrypt(payload)
        async with self._pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO users (user_id, profile_enc, iv, tag, updated_at)
                VALUES ($1, $2, $3, $4, NOW())
                ON CONFLICT (user_id) DO UPDATE
                  SET profile_enc = EXCLUDED.profile_enc,
                      iv          = EXCLUDED.iv,
                      tag         = EXCLUDED.tag,
                      updated_at  = NOW()
            """, profile.user_id, ct, iv, tag)

    async def get_profile(self, user_id: str) -> Optional[UserProfile]:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT profile_enc, iv, tag FROM users WHERE user_id = $1",
                user_id
            )
        if not row:
            return None
        payload = decrypt(bytes(row["profile_enc"]), bytes(row["iv"]), bytes(row["tag"]))
        data = json.loads(payload)
        return UserProfile(
            user_id         = data["user_id"],
            identity_vector = data["identity_vector"],
            persona_config  = data["persona_config"],
        )

    # ── Show record persistence ───────────────────────────────────────────────

    async def save_show(self, record: ShowRecord) -> None:
        segments_meta = [
            {
                "segment_id": s.segment_id,
                "label":      s.label,
                "start_sec":  s.start_sec,
                "end_sec":    s.end_sec,
                "audio_path": s.audio_path,
            }
            for s in record.segments
        ]
        async with self._pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO show_records
                    (user_id, show_date, timestamp, final_script,
                     audio_path, filtered_snap, segments_meta)
                VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7::jsonb)
                ON CONFLICT (user_id, show_date) DO UPDATE
                  SET final_script  = EXCLUDED.final_script,
                      audio_path    = EXCLUDED.audio_path,
                      filtered_snap = EXCLUDED.filtered_snap,
                      segments_meta = EXCLUDED.segments_meta,
                      timestamp     = EXCLUDED.timestamp
            """,
            record.user_id,
            date.fromisoformat(record.show_date),
            datetime.fromisoformat(record.timestamp),
            record.final_script,
            record.audio_path,
            json.dumps(record.filtered_snapshot),
            json.dumps(segments_meta),
        )

    async def get_yesterday_snapshot(self, user_id: str) -> Optional[dict]:
        """Fetch the filtered_snap from the most recent prior show — used by DiffEngine."""
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("""
                SELECT filtered_snap
                FROM show_records
                WHERE user_id = $1
                ORDER BY show_date DESC
                LIMIT 1
            """, user_id)
        if not row or not row["filtered_snap"]:
            return None
        return json.loads(row["filtered_snap"])

    async def get_latest_show(self, user_id: str) -> Optional[ShowRecord]:
        """Return the most recent ShowRecord for a user (for the UI player)."""
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("""
                SELECT user_id, show_date::text, timestamp::text,
                       final_script, audio_path, filtered_snap, segments_meta
                FROM show_records
                WHERE user_id = $1
                ORDER BY show_date DESC
                LIMIT 1
            """, user_id)
        if not row:
            return None

        segs_raw = json.loads(row["segments_meta"] or "[]")
        segments = [
            HotClockSegment(
                segment_id = s["segment_id"],
                label      = s["label"],
                duration_min = 0,
                script     = "",
                audio_path = s.get("audio_path", ""),
                start_sec  = s.get("start_sec", 0),
                end_sec    = s.get("end_sec", 0),
            )
            for s in segs_raw
        ]
        return ShowRecord(
            user_id          = row["user_id"],
            show_date        = row["show_date"],
            timestamp        = row["timestamp"],
            final_script     = row["final_script"] or "",
            audio_path       = row["audio_path"] or "",
            segments         = segments,
            filtered_snapshot = json.loads(row["filtered_snap"] or "{}"),
        )
