"""
Soñadora: boleto recreativo de líneas "seguras" por racha.

Cada pata es una línea que el jugador superó en al menos 8 de sus últimos 10 partidos.
Las patas se suman de la más segura a la menos segura hasta alcanzar el momio meta,
sin tope de patas. No busca ventaja contra la casa: es un boleto para soñar.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import config
from src.data.propline_collector import PropLadder
from src.data.season_stats import normalize_name

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ParlayLeg:
    """Individual proposition in a parlay."""
    player_name: str
    team_abbreviation: str
    opponent: str
    category: str
    line: float
    direction: str  # 'Over' or 'Under'
    odds: float  # Momio decimal estimado de Playdoit
    prob: float  # Fracción de partidos recientes en que superó la línea
    correlation_tag: str  # Racha, p. ej. '9/10'


@dataclass(frozen=True)
class ParlayTicket:
    """Combined ticket with its legs and payout details."""
    ticket_id: str
    legs: List[ParlayLeg]
    combined_odds: float
    stake_mxn: float
    potential_payout_mxn: float
    correlation_rationale: str
    is_valid: bool
    rejection_reason: Optional[str] = None


def playdoit_odds(us_odds: float, profit_factor: float = config.PLAYDOIT_PROFIT_FACTOR) -> float:
    """Estima el momio de Playdoit a partir del de las casas de EE. UU."""
    return round(1.0 + (us_odds - 1.0) * profit_factor, 2)


def streak_leg(
    ladder: PropLadder,
    recent_values: List[float],
    team_abbreviation: str,
    opponent: str,
    streak_games: int = config.PARLAY_STREAK_GAMES,
    streak_hits: int = config.PARLAY_STREAK_HITS,
    min_leg_odds: float = config.PARLAY_MIN_LEG_ODDS,
) -> Optional[ParlayLeg]:
    """La línea más alta de la escalera que el jugador superó en la racha pedida, o None."""
    recent = recent_values[-streak_games:]
    if len(recent) < streak_games:
        return None

    best: Optional[ParlayLeg] = None
    for line in sorted(ladder.prices):
        hits = sum(value > line for value in recent)
        if hits < streak_hits:
            break  # Una línea más alta solo puede tener menos aciertos
        odds = playdoit_odds(ladder.prices[line])
        if odds >= min_leg_odds:
            best = ParlayLeg(
                player_name=ladder.player_name,
                team_abbreviation=team_abbreviation,
                opponent=opponent,
                category=ladder.category,
                line=line,
                direction="Over",
                odds=odds,
                prob=hits / streak_games,
                correlation_tag=f"{hits}/{streak_games}",
            )
    return best


def _name_key(name: str) -> str:
    return normalize_name(name).replace(".", "")


def build_streak_legs(
    ladders: List[PropLadder],
    player_logs: Dict[str, List[Dict[str, Any]]],
    team_abbr_by_name: Dict[str, str],
) -> List[ParlayLeg]:
    """Una pata por escalera cuando el jugador tiene la racha; jugadores sin registro se omiten."""
    logs = {_name_key(name): games for name, games in player_logs.items()}
    legs: List[ParlayLeg] = []
    for ladder in ladders:
        games = logs.get(_name_key(ladder.player_name))
        team = team_abbr_by_name.get(ladder.team_name)
        opponent = team_abbr_by_name.get(ladder.opponent_name)
        if not games or not team or not opponent:
            continue
        leg = streak_leg(ladder, [float(g.get(ladder.category, 0.0)) for g in games], team, opponent)
        if leg:
            legs.append(leg)
    return legs


class ParlayBuilder:
    """Suma patas de la más segura a la menos segura hasta llegar al momio meta."""

    def __init__(
        self,
        target_odds: float = config.PARLAY_TARGET_ODDS,
        fixed_stake_mxn: float = config.PARLAY_FIXED_STAKE,
        weekly_budget_mxn: float = config.WEEKLY_FUN_BUDGET,
        max_legs_per_game: int = config.PARLAY_MAX_LEGS_PER_GAME,
    ) -> None:
        self.target_odds = target_odds
        self.max_legs_per_game = max_legs_per_game
        self.fixed_stake_mxn = fixed_stake_mxn
        self.weekly_budget_mxn = weekly_budget_mxn

    def build_ticket(
        self,
        candidate_legs: List[ParlayLeg],
        spent_this_week_mxn: float = 0.0,
    ) -> Optional[ParlayTicket]:
        if (spent_this_week_mxn + self.fixed_stake_mxn) > self.weekly_budget_mxn:
            logger.warning(
                "Weekly fun budget limit reached ($%.2f / $%.2f MXN). No new parlay recommended.",
                spent_this_week_mxn, self.weekly_budget_mxn
            )
            return None

        # Más segura primero: mejor racha y, a igual racha, el momio más bajo (el mercado la ve más probable)
        ordered = sorted(candidate_legs, key=lambda l: (-l.prob, l.odds))
        legs: List[ParlayLeg] = []
        combined = 1.0
        per_game: Dict[frozenset[str], int] = {}
        for leg in ordered:
            game = frozenset((leg.team_abbreviation, leg.opponent))
            if per_game.get(game, 0) >= self.max_legs_per_game:
                continue
            per_game[game] = per_game.get(game, 0) + 1
            legs.append(leg)
            combined *= leg.odds
            if combined >= self.target_odds:
                combined = round(combined, 2)
                return ParlayTicket(
                    ticket_id=f"PARLAY_{len(legs)}LEG",
                    legs=legs,
                    combined_odds=combined,
                    stake_mxn=self.fixed_stake_mxn,
                    potential_payout_mxn=round(self.fixed_stake_mxn * combined, 2),
                    correlation_rationale=(
                        f"Racha: cada pata superada en {config.PARLAY_STREAK_HITS}+ de los últimos "
                        f"{config.PARLAY_STREAK_GAMES} partidos. Momios Playdoit estimados."
                    ),
                    is_valid=True,
                )

        logger.info(
            "Soñadora: %d patas con racha suman %.2f, sin llegar a %.1f. Sin boleto.",
            len(legs), combined, self.target_odds,
        )
        return None
