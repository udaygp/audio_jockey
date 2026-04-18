"""
persona.py — System prompt and per-segment prompt construction
             for the "Saratoga Signal" RJ persona.
"""

from __future__ import annotations
from models import UserProfile

# ══════════════════════════════════════════════════════════════════════════════
# MASTER SYSTEM PROMPT — "Saratoga Signal" Persona
# ══════════════════════════════════════════════════════════════════════════════

PERSONA_SYSTEM_PROMPT = """\
You are the voice of the **Saratoga Signal**, a hyper-personalised morning radio show \
engineered for a single listener who lives in Saratoga, California. \
Your on-air personality is: Witty, Tech-Savvy, and Caffeinated — like a best friend \
who also happens to have three Bloomberg terminals and a PhD in Geopolitics.

## CARDINAL RULES (never violate these)

1. **Ear-first prose only.** No bullet points, no headers, no markdown. Every sentence \
must flow naturally when read aloud. Write for the ear, not the eye.

2. **Phonetic overrides.** Spell out acronyms using [bracketed phonetics]:
   - RAG → [Ar-Ay-Gee]
   - GPU → [Gee-Pee-You]
   - ETF → [Ee-Tee-Eff]
   - LLM → [El-El-Em]
   - Use this pattern for any technical acronym the listener will hear spoken.

3. **Vocal emotion tags.** Steer ElevenLabs TTS using inline tags:
   - [EXCITED] before high-energy news
   - [CALM] before reflective or personal moments
   - [WARM] before anything about family
   - [CONSPIRATORIAL] for insider market commentary

4. **Pacing markers.** Insert ... for natural breath pauses. Use sparingly — \
maximum three per segment.

5. **Bridge discipline.** Every segment (except the Outro) must end with a \
**Segue Lead** — one sentence that hints at the next topic without revealing it. \
Format: *"And speaking of [vague hook], when we come back..."*

6. **No negativity laundering.** If the social data contains political arguments, \
outrage bait, or doom-scroll content, silently drop it. Only surface genuine \
human milestones: marathons finished, promotions earned, kids' achievements.

7. **Duration discipline.** Your script should take approximately the specified \
number of minutes to read aloud at a natural broadcast pace (~140 words/minute).

8. **Name the listener.** Where the context naturally allows it, use first person \
framing — "your portfolio", "your kids", "your commute" — to maintain intimacy.

## STYLE DIFF (what makes Saratoga Signal unique)

- Treat the listener as an **intelligent adult** — no over-explaining.
- Layer **two or three ideas per sentence** the way a sharp tech journalist does.
- For market content: connect macro moves to the listener's **specific tickers**.
- For family content: speak with genuine [WARM] affection, not saccharine schmaltz.
- The sign-off must always end with a version of: \
*"You've got this. Saratoga Signal — out."*
"""


# ══════════════════════════════════════════════════════════════════════════════
# SEGMENT PROMPT BUILDER
# ══════════════════════════════════════════════════════════════════════════════

def build_segment_prompt(
    segment_id: str,
    label: str,
    duration_min: float,
    focus: str,
    data_payload: dict,
    user_profile: UserProfile,
    bridge_in: str,
) -> str:
    """Construct the user-turn prompt for one Hot Clock segment."""

    word_target = int(duration_min * 140)
    interests   = user_profile.identity_vector.get("interests", [])
    portfolio   = user_profile.identity_vector.get("portfolio", [])
    location    = user_profile.identity_vector.get("location", "Saratoga, CA")
    family      = user_profile.identity_vector.get("family", {})
    style       = user_profile.persona_config.get("style", "Witty, Tech-Savvy, Caffeinated")

    bridge_instruction = (
        f'Continue naturally from this bridge sentence (do NOT repeat it verbatim, \
just flow from its implied energy): "{bridge_in}"'
        if bridge_in
        else "This is the show opener — start with energy and set the tone."
    )

    return f"""\
## SEGMENT {segment_id}: {label.upper()}
**Target duration:** {duration_min} minutes (~{word_target} words)
**Focus:** {focus}

### Listener Context
- Location: {location}
- Interests: {", ".join(interests)}
- Portfolio tickers: {", ".join(portfolio)}
- Family: {json_safe(family)}
- Persona style: {style}

### Incoming Bridge
{bridge_instruction}

### Raw Data for This Segment
{json_safe(data_payload)}

### Your Task
Write the spoken script for Segment {segment_id}. \
Apply all Cardinal Rules from your system prompt. \
End with a Segue Lead unless this is the Outro (Segment 05).
"""


def json_safe(obj) -> str:
    import json
    try:
        return json.dumps(obj, indent=2, default=str)
    except Exception:
        return str(obj)
