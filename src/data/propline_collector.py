"""
PropLine: escaleras de líneas alternas de props para la Soñadora.

Cada escalera junta, por jugador y estadística, el momio del Over en cada línea:
la línea principal ("Over 19.5") y los escalones ("20+ Points" equivale a Over 19.5).
"""

from __future__ import annotations

import logging
import re
import statistics
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

import requests

import config

logger = logging.getLogger(__name__)

_MILESTONE_RE = re.compile(r"^(\d+)\+")


@dataclass(frozen=True)
class PropLadder:
    """Momios del Over de un jugador en una estadística, por línea."""
    player_name: str
    team_name: str
    opponent_name: str
    category: str
    prices: Dict[float, float] = field(default_factory=dict)  # línea -> momio decimal (mediana entre casas)


def american_to_decimal(price: float) -> float:
    return 1.0 + price / 100.0 if price > 0 else 1.0 + 100.0 / abs(price)


def over_line(outcome: Dict[str, Any]) -> Optional[float]:
    """Línea del Over que representa un resultado, o None si no es un Over."""
    name = str(outcome.get("name", ""))
    if name == "Over" and outcome.get("point") is not None:
        return float(outcome["point"])
    m = _MILESTONE_RE.match(name)
    if m:
        return int(m.group(1)) - 0.5
    return None


def parse_ladders(
    event: Dict[str, Any],
    markets: Dict[str, str] = config.PARLAY_PROP_MARKETS,
    bookmakers: tuple[str, ...] = config.PROPLINE_BOOKMAKERS,
) -> List[PropLadder]:
    """Arma las escaleras de un partido con la mediana de los momios de cada casa."""
    home, away = str(event.get("home_team", "")), str(event.get("away_team", ""))
    quotes: Dict[tuple[str, str], Dict[float, List[float]]] = {}
    teams: Dict[str, str] = {}

    for book in event.get("bookmakers", []):
        if book.get("key") not in bookmakers:
            continue
        for market in book.get("markets", []):
            category = markets.get(market.get("key", ""))
            if not category or market.get("period"):
                continue
            for outcome in market.get("outcomes", []):
                line = over_line(outcome)
                player = str(outcome.get("description") or "")
                if line is None or not player or outcome.get("price") is None:
                    continue
                quotes.setdefault((player, category), {}).setdefault(line, []).append(
                    american_to_decimal(float(outcome["price"]))
                )
                if outcome.get("player_team"):
                    teams[player] = str(outcome["player_team"])

    ladders = []
    for (player, category), by_line in quotes.items():
        team = teams.get(player, "")
        if team not in (home, away):
            continue
        ladders.append(PropLadder(
            player_name=player,
            team_name=team,
            opponent_name=away if team == home else home,
            category=category,
            prices={line: round(statistics.median(p), 2) for line, p in by_line.items()},
        ))
    return ladders


def to_odds_api_payload(
    event: Dict[str, Any],
    bookmakers: tuple[str, ...] = config.PROPLINE_CORE_BOOKMAKERS,
) -> Dict[str, Any]:
    """Solo las líneas principales de cada casa, en momio decimal, con la forma de The Odds API."""
    books = []
    for book in event.get("bookmakers", []):
        if book.get("key") not in bookmakers:
            continue
        markets = [
            {
                "key": m.get("key"),
                "outcomes": [
                    {**o, "price": american_to_decimal(float(o["price"]))}
                    for o in m.get("outcomes", [])
                    if o.get("price") is not None
                ],
            }
            for m in book.get("markets", [])
            if m.get("line_type") == "main" and not m.get("period")
        ]
        books.append({"key": book["key"], "markets": markets})
    return {"home_team": event.get("home_team"), "away_team": event.get("away_team"), "bookmakers": books}


class PropLineCollector:
    """Descarga las props de los partidos del día: 1 consulta por la lista y 1 por partido."""

    def __init__(self, api_key: Optional[str] = None, base_url: str = config.PROPLINE_BASE_URL) -> None:
        self.api_key = api_key if api_key is not None else config.PROPLINE_API_KEY
        self.base_url = base_url
        self._payloads: Dict[str, List[Dict[str, Any]]] = {}

    def _get(self, path: str, params: Optional[Dict[str, str]] = None) -> Optional[Any]:
        try:
            res = requests.get(
                f"{self.base_url}{path}",
                params={"apiKey": self.api_key, **(params or {})},
                timeout=15,
            )
            res.raise_for_status()
            return res.json()
        except Exception as e:
            logger.warning("PropLine %s falló: %s", path, e)
            return None

    def get_event_payloads(self, target_date: str) -> List[Dict[str, Any]]:
        """Props de los partidos del día, descargadas una sola vez para el Core y la Soñadora."""
        if target_date in self._payloads:
            return self._payloads[target_date]
        if not self.api_key:
            logger.warning("Sin PROPLINE_API_KEY: sin props de PropLine.")
            return []
        events = self._get("/events") or []
        todays = [
            e for e in events
            if not e.get("live")
            and datetime.fromisoformat(str(e["commence_time"]).replace("Z", "+00:00"))
            .astimezone(config.TZ_INFO).date().isoformat() == target_date
        ]
        markets = ",".join(dict.fromkeys([*config.PROP_MARKETS, *config.PARLAY_PROP_MARKETS]))
        payloads = [p for p in (self._get(f"/events/{e['id']}/odds", {"markets": markets}) for e in todays) if p]
        logger.info("PropLine: props de %d de %d partidos.", len(payloads), len(todays))
        self._payloads[target_date] = payloads
        return payloads

    def get_ladders(self, target_date: str) -> List[PropLadder]:
        return [ladder for p in self.get_event_payloads(target_date) for ladder in parse_ladders(p)]
