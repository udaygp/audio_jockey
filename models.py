"""
models.py — Data models for Saratoga Signal (Phase 2 extended).
"""

from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class UserProfile:
    user_id: str
    identity_vector: dict        # interests, portfolio, family, location
    persona_config: dict         # voice_id, style
    show_timestamp: str = ""     # stamped at runtime by the orchestrator


@dataclass
class HotClockSegment:
    segment_id: str              # "01" … "05"
    label: str
    duration_min: float
    script: str
    # Phase 2: audio metadata populated by AudioEngine
    audio_path: str = ""         # path to rendered .mp3 for this segment
    start_sec: float = 0.0       # offset in the stitched show .mp3
    end_sec: float = 0.0


@dataclass
class ShowRecord:
    """
    Persisted to PostgreSQL after each show run.
    Holds the final script, per-segment audio metadata, and the
    filtered_data snapshot used for Diff Logic.
    """
    user_id: str
    show_date: str               # ISO date "YYYY-MM-DD"
    timestamp: str               # ISO datetime
    final_script: str
    audio_path: str              # path to stitched show .mp3
    segments: list[HotClockSegment] = field(default_factory=list)
    filtered_snapshot: dict = field(default_factory=dict)  # for diff logic


@dataclass
class ShowState:
    """Thin wrapper used outside the graph for serialisation."""
    user_id: str
    timestamp: str
    segments: list[HotClockSegment] = field(default_factory=list)
    final_script: str = ""
