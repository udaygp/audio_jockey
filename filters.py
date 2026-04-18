"""
filters.py — The Clustering Filter.
Removes noise (political rants, doom-scroll content) and surfaces
only genuine human milestones and relevant signals.
"""

from __future__ import annotations


# Sentiment labels that should be silently dropped
_BLOCKED_SENTIMENTS = {
    "political_rant",
    "outrage_bait",
    "doom_scroll",
    "conspiracy",
}

# Keywords that trigger a drop regardless of sentiment label
_BLOCKED_KEYWORDS = [
    "rant", "drama", "feud", "cancel", "boycott", "triggered",
    "fake news", "hoax", "plandemic",
]


class ClusteringFilter:
    """
    Filters raw harvested data before it reaches the Script Architect.

    Rules (from Design Doc §3.B):
    - Drop social posts labelled with a blocked sentiment.
    - Drop posts containing blocked keywords.
    - Keep top-3 friend milestones by a simple "human warmth" ranking.
    - Pass market and geo data through largely unchanged (they are already curated).
    """

    def __init__(self, interests: list[str]):
        self.interests = [i.lower() for i in interests]

    # ── Public API ─────────────────────────────────────────────────────────────

    def run(self, social: dict, market: dict, geo: dict) -> dict:
        return {
            "social": self._filter_social(social),
            "market": self._filter_market(market),
            "geo":    self._filter_geo(geo),
        }

    # ── Private ────────────────────────────────────────────────────────────────

    def _filter_social(self, raw: dict) -> dict:
        family  = raw.get("family", [])
        friends = raw.get("friends", [])

        # Filter friends — remove blocked items, keep top 3
        clean_friends = [
            f for f in friends
            if not self._is_blocked(f)
        ]
        top_friends = self._rank_milestones(clean_friends)[:3]

        return {
            "family":  family,       # Family always passes through unfiltered
            "friends": top_friends,
        }

    def _filter_market(self, raw: dict) -> dict:
        # Pass through; market agent already curates by portfolio
        return raw

    def _filter_geo(self, raw: dict) -> dict:
        # Pass through; add age-appropriate kid's fact selection
        if "kids_facts_pool" in raw:
            raw["selected_kids_fact"] = self._pick_kids_fact(
                raw["kids_facts_pool"]
            )
        return raw

    def _is_blocked(self, item: dict) -> bool:
        sentiment = item.get("sentiment", "").lower()
        if sentiment in _BLOCKED_SENTIMENTS:
            return True
        text = (item.get("event", "") + " " + item.get("note", "")).lower()
        return any(kw in text for kw in _BLOCKED_KEYWORDS)

    def _rank_milestones(self, items: list[dict]) -> list[dict]:
        """
        Score items by 'human warmth':
        +3 for celebratory/inspirational, +2 for proud/milestone,
        +1 for anything else that passed the block filter.
        """
        warmth_map = {
            "celebratory":  3,
            "inspirational": 3,
            "proud":        2,
            "milestone":    2,
            "personal_best": 2,
        }
        def score(item):
            return warmth_map.get(item.get("sentiment", "").lower(), 1)

        return sorted(items, key=score, reverse=True)

    def _pick_kids_fact(self, pool: list[dict]) -> str:
        """Return the fact appropriate for the youngest child (age 2 in mock)."""
        youngest_age = 2    # In production: read from user_profile.family.kids_ages
        for fact in sorted(pool, key=lambda f: f["age_min"]):
            if fact["age_min"] <= youngest_age <= fact["age_max"]:
                return fact["fact"]
        return pool[-1]["fact"] if pool else "Did you know? Honey never spoils."
