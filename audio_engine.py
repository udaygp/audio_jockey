"""
""
audio_engine.py — Phase 2 Audio Engine

Pipeline:
  1. Strip ElevenLabs emotion tags from script text (they steer TTS but aren't spoken)
  2. Call ElevenLabs v2 TTS for each segment's script → individual .mp3 files
  3. Inject music bed for Segment 03 (The Break)
  4. Stitch all segments into a single show .mp3 with crossfades
  5. Return timestamped metadata for the UI progress bar

NOTE on Python 3.13+:
  audioop was removed in Python 3.13. pydub depends on it.
  We use the `audioop-lts` shim which restores the missing module:
      pip install audioop-lts
  That single package makes pydub work again on 3.13+ with zero code changes.
  requirements.txt includes it automatically.
"""

from __future__ import annotations

import os
import re
import asyncio
import tempfile
from pathlib import Path
from typing import Optional

import httpx

# audioop-lts must be imported BEFORE pydub on Python 3.13+
# The import is a no-op on 3.12 and below.
try:
    import audioop  # noqa: F401 — present on Python ≤ 3.12
except ModuleNotFoundError:
    try:
        import audioop_lts as audioop  # noqa: F401 — shim for Python 3.13+
        import sys

        sys.modules["audioop"] = audioop
    except ImportError:
        raise ImportError(
            "audioop is not available and audioop-lts is not installed.\n"
            "Fix: pip install audioop-lts"
        )

from pydub import AudioSegment  # noqa: E402 — must come after audioop shim
from pydub.effects import normalize  # noqa: E402

from models import HotClockSegment

# ══════════════════════════════════════════════════════════════════════════════
# CONSTANTS
# ══════════════════════════════════════════════════════════════════════════════

ELEVENLABS_API_BASE = "https://api.elevenlabs.io/v1"
CROSSFADE_MS = 300  # 300 ms crossfade between segments
MUSIC_BED_VOLUME_DB = -18  # duck music bed relative to voice
SAMPLE_RATE = 44100

# ══════════════════════════════════════════════════════════════════════════════
# TAG STRIPPING
# ══════════════════════════════════════════════════════════════════════════════

# Step 1 — Emotion/directive tags: [ALL_CAPS], [ALL CAPS], [CAPS_UNDERSCORE]
# Broad pattern catches any invented tag like [CLAM], [ENERGETIC], [THOUGHTFUL].
_DIRECTIVE_TAG_RE = re.compile(r'\[[A-Z][A-Z\s_:][^\]]*\]|\[[A-Z]+\]')

# Step 2 — Phonetic overrides like [Ar-Ay-Gee]: mixed-case, keep text, drop brackets.
# Runs AFTER directive tags are gone so [CALM] never reaches this regex.
_PHONETIC_TAG_RE = re.compile(r'\[([A-Za-z][A-Za-z0-9\-]+)\]')


def prepare_tts_text(script: str) -> str:
    """
    Transform scripted text for clean TTS rendering.

    Order matters:
      1. Drop entire [MUSIC_BED ...] lines
      2. Strip ALL-CAPS directive tags: [CALM], [EXCITED], [CLAM], [WARM] ...
      3. Unwrap mixed-case phonetics: [Ar-Ay-Gee] -> Ar-Ay-Gee
      4. Collapse whitespace
    """
    # 1. Drop music bed cue lines entirely
    lines = [ln for ln in script.splitlines()
             if not ln.strip().upper().startswith("[MUSIC_BED")]
    text = " ".join(lines)

    # 2. Strip ALL-CAPS directive/emotion tags (catches any LLM invention)
    text = _DIRECTIVE_TAG_RE.sub("", text)

    # 3. Unwrap phonetic overrides
    text = _PHONETIC_TAG_RE.sub(r'\1', text)

    # 4. Clean up double-spaces
    text = re.sub(r'\s+', ' ', text).strip()
    return text


# ══════════════════════════════════════════════════════════════════════════════
# AUDIO ENGINE
# ══════════════════════════════════════════════════════════════════════════════

class AudioEngine:
    """
    Converts a list of HotClockSegments into a single stitched .mp3.

    Usage:
        engine = AudioEngine(voice_id="ElevenLabs_v2_...", output_dir="./shows")
        segments = await engine.render(segments, show_id="2025-07-15")
        # segments now have .audio_path, .start_sec, .end_sec populated
    """

    def __init__(
            self,
            voice_id: str,
            output_dir: str = "./shows",
            music_bed_path: Optional[str] = None,
    ):
        self.voice_id = voice_id
        self.output_dir = Path(output_dir)
        self.music_bed_path = music_bed_path
        self.api_key = os.environ.get("ELEVENLABS_API_KEY", "")
        self.output_dir.mkdir(parents=True, exist_ok=True)

    # ── Public API ─────────────────────────────────────────────────────────────

    async def render(
            self,
            segments: list[HotClockSegment],
            show_id: str,
    ) -> tuple[list[HotClockSegment], str]:
        """
        Render all segments to audio, stitch, and return:
          - Updated segments list (with audio_path, start_sec, end_sec)
          - Path to the final stitched .mp3
        """
        print("  [AudioEngine] Starting TTS render pipeline...")

        # Step 1: Render each segment to its own .mp3
        rendered: list[tuple[HotClockSegment, AudioSegment]] = []
        for seg in sorted(segments, key=lambda s: s.segment_id):
            audio = await self._render_segment(seg, show_id)
            rendered.append((seg, audio))

        # Step 2: Stitch with crossfades + timestamp each segment
        stitched, updated_segs = self._stitch(rendered, show_id)

        # Step 3: Export final show file
        show_path = str(self.output_dir / f"show_{show_id}.mp3")
        stitched.export(show_path, format="mp3", bitrate="192k")
        print(f"  [AudioEngine] Show exported → {show_path}")

        return updated_segs, show_path

    # ── Segment rendering ──────────────────────────────────────────────────────

    async def _render_segment(
            self, seg: HotClockSegment, show_id: str
    ) -> AudioSegment:
        """
        Dispatch to the correct renderer based on segment type.
        Segment 03 (The Break) uses a music bed rather than TTS.
        """
        if seg.segment_id == "03":
            return self._load_music_bed(seg)

        tts_text = prepare_tts_text(seg.script)
        if not tts_text:
            return AudioSegment.silent(duration=1000)

        audio = await self._call_elevenlabs(tts_text, seg.segment_id, show_id)
        audio = normalize(audio)
        return audio

    async def _call_elevenlabs(
            self,
            text: str,
            segment_id: str,
            show_id: str,
    ) -> AudioSegment:
        """Call ElevenLabs v2 TTS and return an AudioSegment."""

        if not self.api_key:
            print(f"    [AudioEngine] No ELEVENLABS_API_KEY — using silence for seg {segment_id}")
            # Approximate duration: ~140 wpm, 16000 bytes/sec for a stub
            word_count = len(text.split())
            duration_ms = int((word_count / 140) * 60 * 1000)
            return AudioSegment.silent(duration=max(duration_ms, 500))

        url = f"{ELEVENLABS_API_BASE}/text-to-speech/{self.voice_id}"
        headers = {
            "xi-api-key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        }
        payload = {
            "text": text,
            "model_id": "eleven_turbo_v2",
            "voice_settings": {
                "stability": 0.55,
                "similarity_boost": 0.82,
                "style": 0.35,
                "use_speaker_boost": True,
            },
        }

        print(f"    [AudioEngine] Calling ElevenLabs for seg {segment_id} ({len(text.split())} words)...")

        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            audio_bytes = resp.content

        # Write to temp file then load with Pydub
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            f.write(audio_bytes)
            tmp_path = f.name

        audio = AudioSegment.from_mp3(tmp_path)
        Path(tmp_path).unlink(missing_ok=True)
        return audio

    # ── Music bed ──────────────────────────────────────────────────────────────

    def _load_music_bed(self, seg: HotClockSegment) -> AudioSegment:
        """
        Load the music bed file (60 s), duck it, and return.
        Falls back to a silent placeholder if no bed file is configured.
        """
        duration_ms = int(seg.duration_min * 60 * 1000)

        if self.music_bed_path and Path(self.music_bed_path).exists():
            bed = AudioSegment.from_file(self.music_bed_path)
            # Loop if shorter than needed
            while len(bed) < duration_ms:
                bed = bed + bed
            bed = bed[:duration_ms]
            bed = bed + MUSIC_BED_VOLUME_DB  # duck
            # Fade in / fade out
            bed = bed.fade_in(2000).fade_out(2000)
            return bed

        print(f"    [AudioEngine] No music bed configured — using silence for seg {seg.segment_id}")
        return AudioSegment.silent(duration=duration_ms)

    # ── Stitching ──────────────────────────────────────────────────────────────

    def _stitch(
            self,
            rendered: list[tuple[HotClockSegment, AudioSegment]],
            show_id: str,
    ) -> tuple[AudioSegment, list[HotClockSegment]]:
        """
        Concatenate all segments with crossfades.
        Populate start_sec / end_sec / audio_path on each segment.
        """
        print("  [AudioEngine] Stitching segments...")
        combined = AudioSegment.empty()
        cursor_ms = 0
        updated_segs = []

        for i, (seg, audio) in enumerate(rendered):
            # Save individual segment file
            seg_path = str(self.output_dir / f"show_{show_id}_seg{seg.segment_id}.mp3")
            audio.export(seg_path, format="mp3", bitrate="128k")

            start_ms = cursor_ms

            if i == 0:
                combined = audio
            else:
                combined = combined.append(audio, crossfade=CROSSFADE_MS)
                # crossfade overlaps by CROSSFADE_MS, adjust cursor
                start_ms = cursor_ms - CROSSFADE_MS

            end_ms = start_ms + len(audio)
            cursor_ms = end_ms

            updated_seg = HotClockSegment(
                segment_id=seg.segment_id,
                label=seg.label,
                duration_min=seg.duration_min,
                script=seg.script,
                audio_path=seg_path,
                start_sec=round(start_ms / 1000, 2),
                end_sec=round(end_ms / 1000, 2),
            )
            updated_segs.append(updated_seg)
            print(f"    Seg {seg.segment_id}: {updated_seg.start_sec}s → {updated_seg.end_sec}s")

        return combined, updated_segs