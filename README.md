# 📻 Saratoga Signal — Personal RJ Platform (Phase 2)

A LangGraph-orchestrated, agentic RAG platform that generates a **15-minute personalised
morning radio show** — fully scripted, TTS-rendered, and playable in the browser.

---

## Architecture

```
scheduler.py  ──────────────────────────────────────────────────────────
  └─► main.py (generate_show)
        └─► orchestrator.py  (LangGraph StateGraph)
              ├─► agents.py          SocialAgent / MarketAgent / GeoAgent  [parallel]
              ├─► filters.py         ClusteringFilter  (noise removal)
              ├─► diff_engine.py     DiffEngine  (stale content suppression)
              ├─► persona.py         Saratoga Signal system prompt
              ├─► audio_engine.py    ElevenLabs TTS + Pydub stitching
              ├─► vault.py           PostgreSQL Identity Vault (AES-256)
              └─► models.py          UserProfile / HotClockSegment / ShowRecord

ui_server.py  ── FastAPI + React player (segment progress bar + scrubber)
```

### Hot Clock (15 min)

| # | Segment | Duration | Agent |
|---|---------|----------|-------|
| 01 | Intro | 1.5 min | Geo |
| 02 | The Circle | 4.0 min | Social |
| 03 | The Break | 1.0 min | Music bed |
| 04 | War Room | 7.0 min | Market / Tech (diff-filtered) |
| 05 | Outro | 1.5 min | Geo + Kids Fact |

---

## Quickstart

### 1 — Dependencies

```bash
pip install -r requirements.txt
brew install ffmpeg          # macOS  (or: apt install ffmpeg)
```

### 2 — Environment variables

```bash
export ANTHROPIC_API_KEY="sk-ant-..."
export ELEVENLABS_API_KEY="..."            # optional — silence used if absent
export DATABASE_URL="postgresql://localhost/saratoga_signal"
export VAULT_KEY="$(python -c "import secrets,base64; print(base64.b64encode(secrets.token_bytes(32)).decode())")"
export MUSIC_BED_PATH="./assets/morning_bed.mp3"  # optional
export DEFAULT_USER_ID="usr_saratoga_001"
```

### 3 — Run modes

```bash
# Mock everything — print script to stdout
python main.py

# Write script to file
python main.py --output show.txt

# Full pipeline with Vault persistence
python main.py --with-vault

# Start the 07:00 scheduler (runs forever)
python scheduler.py

# Fire immediately + keep scheduler alive
python scheduler.py --run-now

# Start the UI player  →  http://localhost:8000
uvicorn ui_server:app --reload --port 8000
```

---

## Phase 2 Components

### `vault.py` — Identity Vault
- AES-256-GCM encryption of all user profiles at rest (random 96-bit nonce per write)
- `upsert_profile` / `get_profile` for user CRUD
- `save_show` / `get_latest_show` for show persistence
- `get_yesterday_snapshot` feeds the DiffEngine

### `diff_engine.py` — Stale Content Diff
- Compares today's `filtered_data` against yesterday's persisted snapshot
- Drops portfolio tickers where `|Δchange_pct| < 0.5%` and analyst note is unchanged
- Tech signals always pass through (inherently daily)
- Civic geo updates suppressed if text is identical to yesterday

### `audio_engine.py` — TTS + Stitching
- Strips `[EMOTION]` steering tags before sending to ElevenLabs
- Unwraps `[Ar-Ay-Gee]` phonetics (brackets dropped, text kept for TTS)
- Renders each segment individually, stitches with 300 ms crossfades
- Writes `shows/show_YYYY-MM-DD.mp3` + per-segment files with start/end timestamps
- Graceful fallback to proportional silence if `ELEVENLABS_API_KEY` is absent

### `scheduler.py` — Daily Cron
- APScheduler + AsyncIO, fires at 07:00 `America/Los_Angeles`
- 5-minute misfire grace window for process restarts
- `--run-now` flag for immediate testing without waiting for 7am

### `ui_server.py` — Browser Player
- FastAPI serves `.mp3` files with HTTP Range support for seeking
- Inline React player: colour-coded segment track, scrubber, ±15 s buttons
- Clicking a segment label jumps audio to that time offset
- Falls back to mock segment data if Vault is unavailable

---

## Security

- AES-256-GCM — random 96-bit nonce per write, auth tag verified on decrypt
- `VAULT_KEY` lives in env only — never written to disk
- `raw_social` is zeroed in graph state immediately after `assemble_and_persist` (TTL)
- OAuth scopes: `user_posts` and `read_insights` only

---

## Wiring Up Real APIs

| Agent | File | Real API |
|-------|------|----------|
| `SocialAgent` | `agents.py` | Meta Graph API (OAuth) |
| `MarketAgent` | `agents.py` | YFinance + AlphaVantage |
| `GeoAgent` | `agents.py` | OpenWeatherMap + Saratoga.gov scraper |
