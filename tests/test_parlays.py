"""
Unit tests for LineEvaluator and the Soñadora (streak legs, PropLine ladders, ticket building).
"""

import pytest
from src.models.player_props import PlayerPropsModel
from src.models.line_evaluator import LineEvaluator
from src.data.propline_collector import PropLadder, over_line, parse_ladders
from src.models.parlay_builder import ParlayBuilder, ParlayLeg, build_streak_legs, playdoit_odds, streak_leg


def test_line_evaluator_trap_detection():
    """
    Verify that moving an alternative line with disproportionate multiplier reduction
    is identified as a 'TRAMPA MATEMÁTICA / TRAP'.
    """
    props_model = PlayerPropsModel()
    evaluator = LineEvaluator(props_model)

    dist = props_model.fit_distribution(
        player_name="Luka Doncic",
        team_abbreviation="DAL",
        category="pts",
        baseline_stat=32.0,
        team_pace=100.0,
        expected_game_pace=100.0,
    )

    # Standard line: 31.5 @ 1.85
    # Alternative line lower: 25.5, but offered multiplier slashed to 1.15
    res = evaluator.evaluate_alternative_line(
        distribution=dist,
        standard_line=31.5,
        standard_multiplier=1.85,
        alt_line=25.5,
        alt_multiplier=1.15,
    )

    assert "TRAP" in res.verdict.upper() or "TRAMPA" in res.verdict.upper()
    assert res.alt_ev_percent < 0.0 or res.alt_ev_percent < res.standard_ev_percent


def test_line_evaluator_positive_value():
    """
    Verify that when an alternative line offers positive EV and fair multiplier,
    it is labeled as '+EV VALUE'.
    """
    props_model = PlayerPropsModel()
    evaluator = LineEvaluator(props_model)

    dist = props_model.fit_distribution(
        player_name="Nikola Jokic",
        team_abbreviation="DEN",
        category="ast",
        baseline_stat=9.8,
        team_pace=99.0,
        expected_game_pace=103.0,  # Fast game
    )

    # Line is 8.5, model expects ~10.2 ast. Multiplier 2.10 is very generous (+EV)
    res = evaluator.evaluate_alternative_line(
        distribution=dist,
        standard_line=9.5,
        standard_multiplier=1.85,
        alt_line=8.5,
        alt_multiplier=1.80,
    )

    assert "+EV VALUE" in res.verdict
    assert res.alt_ev_percent > 0.0



def _ladder(prices, category="pts", player="Bam Adebayo"):
    return PropLadder(player, "Miami Heat", "Washington Wizards", category, prices)


def _leg(odds, prob=0.8, name="P", team="MIA", opp="WAS"):
    return ParlayLeg(name, team, opp, "pts", 10.5, "Over", odds, prob, "8/10")


def test_over_line_reads_main_lines_and_milestones():
    assert over_line({"name": "Over", "point": 19.5}) == 19.5
    assert over_line({"name": "20+ Points", "point": None}) == 19.5
    assert over_line({"name": "Under", "point": 19.5}) is None


def test_parse_ladders_uses_median_of_sportsbooks_and_skips_dfs():
    def book(key, price):
        return {"key": key, "markets": [{"key": "player_points", "period": None, "outcomes": [
            {"name": "20+ Points", "description": "Bam Adebayo", "price": price, "player_team": "Miami Heat"},
        ]}]}
    event = {"home_team": "Miami Heat", "away_team": "Washington Wizards", "bookmakers": [
        book("draftkings", -110), book("fanduel", -120), book("betmgm", -130), book("prizepicks", 500),
    ]}
    [ladder] = parse_ladders(event)
    assert ladder.opponent_name == "Washington Wizards"
    assert ladder.prices == {19.5: round(1 + 100 / 120, 2)}


def test_playdoit_odds_scale_the_profit():
    # Buddy Hield Over 2.5 REB: EE. UU. 1.45, Playdoit 1.41
    assert playdoit_odds(1.45, profit_factor=0.82) == 1.37
    assert playdoit_odds(1.45, profit_factor=1.0) == 1.45


def test_streak_leg_takes_highest_line_with_eight_of_ten():
    values = [25, 22, 21, 20, 24, 18, 23, 26, 17, 22]
    ladder = _ladder({14.5: 1.10, 17.5: 1.40, 19.5: 1.70, 21.5: 2.20})
    leg = streak_leg(ladder, values, "MIA", "WAS")
    # 19.5: superada en 8 de 10; 21.5: solo en 6
    assert leg.line == 19.5 and leg.correlation_tag == "8/10" and leg.prob == 0.8
    assert leg.odds == playdoit_odds(1.70)


def test_streak_leg_uses_only_last_ten_games_and_needs_ten():
    ladder = _ladder({19.5: 1.70})
    assert streak_leg(ladder, [25] * 9, "MIA", "WAS") is None
    assert streak_leg(ladder, [5] * 5 + [25] * 10, "MIA", "WAS").correlation_tag == "10/10"


def test_streak_leg_skips_lines_paying_too_little():
    ladder = _ladder({4.5: 1.05, 9.5: 1.10})
    assert streak_leg(ladder, [30] * 10, "MIA", "WAS") is None


def test_build_streak_legs_matches_names_and_teams():
    logs = {"bam adebayo": [{"pts": 25.0}] * 10}
    teams = {"Miami Heat": "MIA", "Washington Wizards": "WAS"}
    [leg] = build_streak_legs([_ladder({19.5: 1.70}, player="Bam Adebayo")], logs, teams)
    assert (leg.team_abbreviation, leg.opponent) == ("MIA", "WAS")
    assert build_streak_legs([_ladder({19.5: 1.70}, player="Otro Jugador")], logs, teams) == []


def test_builder_adds_safest_legs_until_target_without_leg_cap():
    builder = ParlayBuilder(target_odds=10.0, fixed_stake_mxn=20.0, weekly_budget_mxn=150.0, max_legs_per_game=20)
    legs = [_leg(1.25, 0.8, f"P{i}") for i in range(12)] + [_leg(1.20, 1.0, "Safe")]
    ticket = builder.build_ticket(legs)
    assert ticket.legs[0].player_name == "Safe"
    assert len(ticket.legs) == 11  # 1.20 × 1.25^10 = 11.18; con una menos, 8.94
    assert ticket.combined_odds >= 10.0
    assert ticket.potential_payout_mxn == pytest.approx(20.0 * ticket.combined_odds, abs=0.01)


def test_builder_returns_none_when_legs_cannot_reach_target():
    builder = ParlayBuilder(target_odds=10.0)
    assert builder.build_ticket([_leg(1.3, name=f"P{i}") for i in range(3)]) is None


def test_builder_caps_legs_per_game_for_playdoit_sgp():
    builder = ParlayBuilder(target_odds=10.0, max_legs_per_game=3)
    same_game = [_leg(1.5, 1.0, f"P{i}") for i in range(5)]
    other_game = [_leg(1.5, 0.8, f"Q{i}", team="CLE", opp="CHI") for i in range(5)]
    ticket = builder.build_ticket(same_game + other_game)
    games = [frozenset((l.team_abbreviation, l.opponent)) for l in ticket.legs]
    assert max(games.count(g) for g in set(games)) == 3
    assert builder.build_ticket(same_game) is None  # 1.5³ no llega a 10


def test_builder_respects_weekly_budget():
    builder = ParlayBuilder(target_odds=2.0, fixed_stake_mxn=20.0, weekly_budget_mxn=150.0)
    assert builder.build_ticket([_leg(3.0)], spent_this_week_mxn=140.0) is None
