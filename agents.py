"""
agents.py — Mock Harvesting Agents (Social, Market, Geo).
Replace each fetch() with real API calls when keys are available.
"""

from __future__ import annotations
import asyncio
import random
from datetime import datetime


class SocialAgent:
    """
    Production: Meta Graph API via OAuth (user_posts + read_insights scopes).
    Mock: Returns curated friend/family milestones.
    TTL enforcement: caller must purge raw_social after script finalisation.
    """

    def __init__(self, user_id: str):
        self.user_id = user_id

    async def fetch(self) -> dict:
        await asyncio.sleep(0.1)   # simulate network latency
        return {
            "source": "mock_meta_graph",
            "fetched_at": datetime.now().isoformat(),
            "family": [
                {
                    "name": "Anusha (spouse)",
                    "event": "Stared working on Personal intelligence with Deep Mind",
                    "sentiment": "celebratory",
                },
                {
                    "name": "Aadya (age 6)",
                    "event": "Did a fantastic job with her worksheets last night!",
                    "sentiment": "proud",
                },
                {
                    "name": "Ira (age 1)",
                    "event": "Has been babbling new words, that sounds so cute",
                    "sentiment": "delightful",
                },
            ],
            "friends": [
                {
                    "name": "Friend 1",
                    "event": "Finished the San Francisco Marathon — 3:47, a personal best.",
                    "sentiment": "inspirational",
                },
                {
                    "name": "Friend 2.",
                    "event": "Posted a 47-tweet thread about crypto regulation. Multiple replies angry.",
                    "sentiment": "political_rant",   # ClusteringFilter will drop this
                },
            ],
        }


class MarketAgent:
    """
    Production: YFinance for real-time prices + AlphaVantage for dividend data.
    Mock: Returns plausible snapshot data for the user's portfolio.
    """

    def __init__(self, portfolio: list[str]):
        self.portfolio = portfolio

    async def fetch(self) -> dict:
        await asyncio.sleep(0.1)
        snapshots = {
            "VZ": {
                "price": 41.23,
                "change_pct": -0.8,
                "dividend_yield": 6.71,
                "ex_div_date": "2025-07-08",
                "note": "Yield holding above 6.5% despite rate uncertainty.",
            },
            "PG": {
                "price": 163.44,
                "change_pct": 0.4,
                "dividend_yield": 2.42,
                "ex_div_date": "2025-07-18",
                "note": "Defensive play; consumer staples resilient in current macro.",
            },
            "IEF": {
                "price": 95.10,
                "change_pct": 0.2,
                "dividend_yield": 3.90,
                "ex_div_date": "2025-07-01",
                "note": "7-10Y Treasury [Ee-Tee-Eff]; duration play if Fed pivots in Q3.",
            },
        }
        tech_signals = {
            "B200_GPU": {
                "status": "Allocation waitlists extending to Q1 2026 for hyperscalers.",
                "vs_H100": "Roughly 4x throughput on [Ar-Ay-Gee] inference workloads.",
                "implication": "Cloud spot pricing for H100s may compress as B200 ramps.",
            },
            "geostrategy": {
                "headline": "Taiwan Strait shipping lanes: Lloyd's war-risk premiums up 18bps.",
                "implication": "Potential supply-chain overhang for TSMC-dependent GPU roadmaps.",
            },
        }
        return {
            "source": "mock_yfinance_alphavantage",
            "fetched_at": datetime.now().isoformat(),
            "portfolio": {t: snapshots[t] for t in self.portfolio if t in snapshots},
            "tech_signals": tech_signals,
        }


class GeoAgent:
    """
    Production: OpenWeatherMap API + Saratoga.gov civic scraper.
    Mock: Returns contextual morning data for Saratoga, CA.
    """

    def __init__(self, location: str):
        self.location = location

    async def fetch(self) -> dict:
        await asyncio.sleep(0.05)
        hour = datetime.now().hour
        vibe = (
            "golden-hour haze"   if 6  <= hour < 9  else
            "mid-morning crisp"  if 9  <= hour < 11 else
            "bright and sharp"   if 11 <= hour < 14 else
            "late-afternoon gold"
        )
        return {
            "source": "mock_weather_civic",
            "fetched_at": datetime.now().isoformat(),
            "location": self.location,
            "weather": {
                "condition": "Partly cloudy",
                "temp_f": 68,
                "feels_like_f": 65,
                "wind": "Light westerly, 7 mph",
                "vibe": vibe,
                "commute_note": "No major incidents on Hwy 85 or Hwy 17. Clean run expected.",
            },
            "civic": {
                "saratoga_gov_update": "City Council approved the downtown Heritage Oak preservation plan last night.",
                "local_event": "Saratoga Farmers Market opens Saturday 9am — stone fruit season peak.",
            },
            "kids_facts_pool": [
                {"age_min": 2, "age_max": 4,  "fact": "Octopuses have three hearts and blue blood."},
                {"age_min": 5, "age_max": 8,  "fact": "A bolt of lightning is five times hotter than the surface of the sun."},
                {"age_min": 9, "age_max": 12, "fact": "The Great Wall of China is not visible from space — that's a myth!"},
            ],
        }
