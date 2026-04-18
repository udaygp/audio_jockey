"""
diff_engine.py — Stale Content Diff Logic (Phase 2)

Compares today's filtered_data snapshot against yesterday's persisted snapshot.
Only surfaces *changed* signals in the War Room segment to prevent the show
from repeating the same market commentary every morning.
"""

from __future__ import annotations

from typing import Optional


# ══════════════════════════════════════════════════════════════════════════════
# DIFF ENGINE
# ══════════════════════════════════════════════════════════════════════════════

class DiffEngine:
    """
    Produces a 'delta' dict that the Script Architect uses instead of raw data
    when building Segment 04 (War Room).

    Rules:
    - Portfolio prices: flag if change > PRICE_CHANGE_THRESHOLD % vs yesterday
    - Tech signals: always include (they change meaningfully day-to-day)
    - Geo/civic: include if the text content has changed
    - Social: always fresh (family/friends don't repeat)
    """

    PRICE_CHANGE_THRESHOLD = 0.5   # percent — below this, price is "stale"

    def __init__(self, yesterday: Optional[dict]):
        self.yesterday = yesterday or {}

    # ── Public API ─────────────────────────────────────────────────────────────

    def compute(self, today: dict) -> dict:
        """
        Returns a filtered view of today's data containing only
        meaningfully changed signals. Passes social & geo through unchanged.
        """
        return {
            "social":  today.get("social", {}),
            "market":  self._diff_market(today.get("market", {})),
            "geo":     self._diff_geo(today.get("geo", {})),
        }

    def get_staleness_report(self, today: dict) -> dict:
        """
        Returns a human-readable dict describing what was dropped as stale.
        Useful for debugging and for the orchestrator's log.
        """
        if not self.yesterday:
            return {"note": "No prior snapshot — everything treated as fresh."}

        report = {}
        today_port  = today.get("market", {}).get("portfolio", {})
        yest_port   = self.yesterday.get("market", {}).get("portfolio", {})

        stale_tickers = []
        for ticker, data in today_port.items():
            if ticker in yest_port:
                delta = abs(
                    data.get("change_pct", 0) - yest_port[ticker].get("change_pct", 0)
                )
                if delta < self.PRICE_CHANGE_THRESHOLD:
                    stale_tickers.append(ticker)

        report["stale_tickers"] = stale_tickers
        report["fresh_tickers"] = [t for t in today_port if t not in stale_tickers]
        return report

    # ── Private ────────────────────────────────────────────────────────────────

    def _diff_market(self, today_market: dict) -> dict:
        if not self.yesterday:
            return today_market

        yest_market = self.yesterday.get("market", {})
        yest_port   = yest_market.get("portfolio", {})
        today_port  = today_market.get("portfolio", {})

        fresh_portfolio = {}
        stale_notes = []

        for ticker, data in today_port.items():
            if ticker not in yest_port:
                # Never seen before — always include
                fresh_portfolio[ticker] = data
                continue

            price_delta = abs(
                data.get("change_pct", 0) - yest_port[ticker].get("change_pct", 0)
            )
            note_changed = data.get("note", "") != yest_port[ticker].get("note", "")
            ex_div_changed = data.get("ex_div_date", "") != yest_port[ticker].get("ex_div_date", "")

            if price_delta >= self.PRICE_CHANGE_THRESHOLD or note_changed or ex_div_changed:
                fresh_portfolio[ticker] = data
            else:
                stale_notes.append(f"{ticker} unchanged (Δ{price_delta:.2f}%)")

        result = dict(today_market)
        result["portfolio"] = fresh_portfolio

        if stale_notes:
            result["_stale_dropped"] = stale_notes

        # Tech signals always pass through — they change meaningfully every day
        return result

    def _diff_geo(self, today_geo: dict) -> dict:
        if not self.yesterday:
            return today_geo

        yest_geo = self.yesterday.get("geo", {})

        # Only flag civic updates as changed if the text differs
        today_civic = today_geo.get("civic", {})
        yest_civic  = yest_geo.get("civic", {})

        if today_civic == yest_civic:
            result = dict(today_geo)
            result["civic"] = {"_note": "No new civic updates since yesterday."}
            return result

        return today_geo
