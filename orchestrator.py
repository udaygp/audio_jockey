"""
orchestrator.py — Saratoga Signal LangGraph Orchestrator (Phase 2)

New in Phase 2:
  - synthesize() pulls yesterday's snapshot from the Vault and runs DiffEngine
  - assemble_script() hands off to AudioEngine for TTS + stitching
  - final ShowRecord is persisted to the Vault
  - raw_social is purged after assembly (TTL enforcement)
"""

from __future__ import annotations

import json
import asyncio
from datetime import datetime, date
from typing import TypedDict, Annotated, Optional
import operator

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver

import anthropic

from agents import SocialAgent, MarketAgent, GeoAgent
from models import UserProfile, ShowState, HotClockSegment, ShowRecord
from persona import PERSONA_SYSTEM_PROMPT, build_segment_prompt
from filters import ClusteringFilter
from diff_engine import DiffEngine
from audio_engine import AudioEngine


# ══════════════════════════════════════════════════════════════════════════════
# STATE SCHEMA
# ══════════════════════════════════════════════════════════════════════════════

class ShowGraphState(TypedDict):
    user_profile:       UserProfile
    raw_social:         dict
    raw_market:         dict
    raw_geo:            dict
    filtered_data:      dict      # post-ClusteringFilter
    diff_data:          dict      # post-DiffEngine (fed to script nodes)
    segments:           Annotated[list[HotClockSegment], operator.add]
    bridge_sentence:    str
    final_script:       str
    audio_path:         str       # path to stitched show .mp3
    errors:             Annotated[list[str], operator.add]
    # Injected at graph-build time (not serialised)
    _vault:             Optional[object]


# ══════════════════════════════════════════════════════════════════════════════
# NODE FUNCTIONS
# ══════════════════════════════════════════════════════════════════════════════

async def init_state(state: ShowGraphState) -> ShowGraphState:
    print("  [Orchestrator] Initializing show state...")
    profile = state["user_profile"]
    profile.show_timestamp = datetime.now().isoformat()
    return {"user_profile": profile, "bridge_sentence": ""}


async def fetch_social(state: ShowGraphState) -> ShowGraphState:
    agent = SocialAgent(user_id=state["user_profile"].user_id)
    return {"raw_social": await agent.fetch()}


async def fetch_market(state: ShowGraphState) -> ShowGraphState:
    agent = MarketAgent(portfolio=state["user_profile"].identity_vector["portfolio"])
    return {"raw_market": await agent.fetch()}


async def fetch_geo(state: ShowGraphState) -> ShowGraphState:
    agent = GeoAgent(location=state["user_profile"].identity_vector["location"])
    return {"raw_geo": await agent.fetch()}


async def synthesize(state: ShowGraphState) -> ShowGraphState:
    """
    1. Run ClusteringFilter to remove social noise.
    2. Pull yesterday's snapshot from Vault.
    3. Run DiffEngine to strip stale market data.
    """
    print("  [Orchestrator] Synthesizing + diffing data...")

    cf = ClusteringFilter(interests=state["user_profile"].identity_vector["interests"])
    filtered = cf.run(
        social=state["raw_social"],
        market=state["raw_market"],
        geo=state["raw_geo"],
    )

    # Fetch yesterday's snapshot for diff logic
    yesterday = None
    vault = state.get("_vault")
    if vault:
        try:
            yesterday = await vault.get_yesterday_snapshot(state["user_profile"].user_id)
        except Exception as e:
            print(f"  [Orchestrator] Vault snapshot fetch failed: {e} — treating all as fresh")

    diff = DiffEngine(yesterday=yesterday)
    diff_data = diff.compute(filtered)

    staleness = diff.get_staleness_report(filtered)
    if staleness.get("stale_tickers"):
        print(f"  [DiffEngine] Stale tickers dropped: {staleness['stale_tickers']}")

    return {"filtered_data": filtered, "diff_data": diff_data}


# ── Script generation helpers ──────────────────────────────────────────────────

async def _generate_segment(
    client: anthropic.Anthropic,
    segment_id: str,
    label: str,
    duration_min: float,
    focus: str,
    data_payload: dict,
    user_profile: UserProfile,
    bridge_in: str,
) -> tuple[HotClockSegment, str]:

    prompt = build_segment_prompt(
        segment_id=segment_id,
        label=label,
        duration_min=duration_min,
        focus=focus,
        data_payload=data_payload,
        user_profile=user_profile,
        bridge_in=bridge_in,
    )

    print(f"  [Script Architect] Generating segment {segment_id}: {label} ...")

    response = client.messages.create(
        model="claude-opus-4-5",
        max_tokens=1500,
        system=PERSONA_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    )

    raw_text = response.content[0].text.strip()
    sentences = [s.strip() for s in raw_text.replace("\n", " ").split(".") if s.strip()]
    bridge_out = sentences[-1] + "." if sentences else ""

    seg = HotClockSegment(
        segment_id=segment_id,
        label=label,
        duration_min=duration_min,
        script=raw_text,
    )
    return seg, bridge_out


async def script_intro(state: ShowGraphState) -> ShowGraphState:
    client = anthropic.Anthropic()
    seg, bridge = await _generate_segment(
        client=client, segment_id="01", label="Intro", duration_min=1.5,
        focus="Weather, time of day, and the overall vibe for the commute.",
        data_payload=state["diff_data"].get("geo", {}),
        user_profile=state["user_profile"], bridge_in="",
    )
    return {"segments": [seg], "bridge_sentence": bridge}


async def script_circle(state: ShowGraphState) -> ShowGraphState:
    client = anthropic.Anthropic()
    seg, bridge = await _generate_segment(
        client=client, segment_id="02", label="The Circle", duration_min=4.0,
        focus="Family updates first, then the top 3 friend milestones worth celebrating.",
        data_payload=state["diff_data"].get("social", {}),
        user_profile=state["user_profile"], bridge_in=state["bridge_sentence"],
    )
    return {"segments": [seg], "bridge_sentence": bridge}


async def script_break(state: ShowGraphState) -> ShowGraphState:
    seg = HotClockSegment(
        segment_id="03", label="The Break", duration_min=1.0,
        script="[MUSIC_BED: upbeat_morning_transition — 60s — fade_in_fade_out]",
    )
    return {"segments": [seg]}


async def script_war_room(state: ShowGraphState) -> ShowGraphState:
    client = anthropic.Anthropic()
    seg, bridge = await _generate_segment(
        client=client, segment_id="04", label="War Room", duration_min=7.0,
        focus="GPU hardware trends (B200 vs H100), dividend portfolio moves, geostrategy angles.",
        data_payload=state["diff_data"].get("market", {}),
        user_profile=state["user_profile"], bridge_in=state["bridge_sentence"],
    )
    return {"segments": [seg], "bridge_sentence": bridge}


async def script_outro(state: ShowGraphState) -> ShowGraphState:
    client = anthropic.Anthropic()
    kids_ages = state["user_profile"].identity_vector.get("family", {}).get("kids_ages", [])
    data = {**state["diff_data"].get("geo", {}), "kids_ages": kids_ages}
    seg, _ = await _generate_segment(
        client=client, segment_id="05", label="Outro", duration_min=1.5,
        focus="A single fun 'Kid's Fact' appropriate for the youngest child's age, then a warm sign-off.",
        data_payload=data,
        user_profile=state["user_profile"], bridge_in=state["bridge_sentence"],
    )
    return {"segments": [seg], "bridge_sentence": ""}


async def render_audio(state: ShowGraphState) -> ShowGraphState:
    """
    Phase 2: Hand off scripts to AudioEngine for TTS rendering + stitching.
    Populates start_sec / end_sec / audio_path on each segment.
    """
    print("  [Orchestrator] Handing off to AudioEngine...")

    persona  = state["user_profile"].persona_config
    voice_id = persona.get("voice_id", "")
    show_id  = date.today().isoformat()

    engine = AudioEngine(
        voice_id=voice_id,
        output_dir="./shows",
        music_bed_path=os.environ.get("MUSIC_BED_PATH"),
    )

    try:
        updated_segs, show_path = await engine.render(
            segments=state["segments"],
            show_id=show_id,
        )
        return {"segments": updated_segs, "audio_path": show_path}
    except Exception as e:
        print(f"  [AudioEngine] Error: {e} — continuing without audio")
        return {"errors": [f"AudioEngine: {e}"], "audio_path": ""}


async def assemble_and_persist(state: ShowGraphState) -> ShowGraphState:
    """
    1. Assemble final script string.
    2. Persist ShowRecord to Vault (includes filtered_snapshot for tomorrow's diff).
    3. TTL enforcement: purge raw_social from state.
    """
    print("  [Orchestrator] Assembling final script and persisting to Vault...")

    lines = [
        f"# SARATOGA SIGNAL — {state['user_profile'].show_timestamp}",
        f"# Total segments: {len(state['segments'])}",
        "",
    ]
    for seg in sorted(state["segments"], key=lambda s: s.segment_id):
        lines += [
            f"## [{seg.segment_id}] {seg.label.upper()}  ({seg.duration_min} min)",
            seg.script,
            "",
        ]
    final_script = "\n".join(lines)

    # Persist to Vault if available
    vault = state.get("_vault")
    if vault:
        record = ShowRecord(
            user_id           = state["user_profile"].user_id,
            show_date         = date.today().isoformat(),
            timestamp         = state["user_profile"].show_timestamp,
            final_script      = final_script,
            audio_path        = state.get("audio_path", ""),
            segments          = state["segments"],
            filtered_snapshot = state.get("filtered_data", {}),
        )
        try:
            await vault.save_show(record)
            print("  [Vault] ShowRecord persisted.")
        except Exception as e:
            print(f"  [Vault] Persist failed: {e}")

    # TTL enforcement: purge raw social data
    return {
        "final_script": final_script,
        "raw_social":   {},     # ← purged
    }


# ══════════════════════════════════════════════════════════════════════════════
# GRAPH BUILDER
# ══════════════════════════════════════════════════════════════════════════════

import os   # needed for MUSIC_BED_PATH


def build_graph() -> StateGraph:
    g = StateGraph(ShowGraphState)

    g.add_node("init",                 init_state)
    g.add_node("fetch_social",         fetch_social)
    g.add_node("fetch_market",         fetch_market)
    g.add_node("fetch_geo",            fetch_geo)
    g.add_node("synthesize",           synthesize)
    g.add_node("script_intro",         script_intro)
    g.add_node("script_circle",        script_circle)
    g.add_node("script_break",         script_break)
    g.add_node("script_war_room",      script_war_room)
    g.add_node("script_outro",         script_outro)
    g.add_node("render_audio",         render_audio)
    g.add_node("assemble_and_persist", assemble_and_persist)

    g.set_entry_point("init")

    # Parallel harvesting
    g.add_edge("init",         "fetch_social")
    g.add_edge("init",         "fetch_market")
    g.add_edge("init",         "fetch_geo")

    # Converge → synthesize (+ diff)
    g.add_edge("fetch_social", "synthesize")
    g.add_edge("fetch_market", "synthesize")
    g.add_edge("fetch_geo",    "synthesize")

    # Sequential scripting
    g.add_edge("synthesize",        "script_intro")
    g.add_edge("script_intro",      "script_circle")
    g.add_edge("script_circle",     "script_break")
    g.add_edge("script_break",      "script_war_room")
    g.add_edge("script_war_room",   "script_outro")
    g.add_edge("script_outro",      "render_audio")
    g.add_edge("render_audio",      "assemble_and_persist")
    g.add_edge("assemble_and_persist", END)

    return g.compile(checkpointer=MemorySaver())


# ══════════════════════════════════════════════════════════════════════════════
# RUNNER
# ══════════════════════════════════════════════════════════════════════════════

async def run_show(profile: UserProfile, vault=None) -> str:
    """Run the show and return the final script string."""
    graph = build_graph()
    initial_state: ShowGraphState = {
        "user_profile":    profile,
        "raw_social":      {},
        "raw_market":      {},
        "raw_geo":         {},
        "filtered_data":   {},
        "diff_data":       {},
        "segments":        [],
        "bridge_sentence": "",
        "final_script":    "",
        "audio_path":      "",
        "errors":          [],
        "_vault":          vault,
    }
    config = {"configurable": {"thread_id": profile.user_id}}
    print("\n🎙  SARATOGA SIGNAL — Show generation starting...\n")
    final = await graph.ainvoke(initial_state, config=config)
    print("\n✅  Script complete.\n")
    return final["final_script"]
