"""Parameter sweep over a tunable strategy knob.

Example:
    python3 sweep.py --vary aggressiveness --values 0.0,0.3,0.6,1.0,1.4,1.8 \
        --opponent spades-online --games 50

Reports win rate (with Wilson CI) and avg score per value.
Currently supports the `aggressiveness` knob of the aggressive strategy.
Extending: add another knob to make_aggressive and another --vary branch here.
"""
from __future__ import annotations

import argparse
import math
import random
import sys
from dataclasses import dataclass

from engine import play_game
from strategies import make_aggressive, get


@dataclass
class SweepPoint:
    value: float
    wins: int
    games: int
    avg_score_self: float
    avg_score_opp: float


def wilson_ci(wins: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a binomial proportion."""
    if n == 0:
        return (0.0, 0.0)
    p = wins / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def run_point(aggressiveness: float, opponent_name: str, games: int, seed: int) -> SweepPoint:
    random.seed(seed)
    strat = make_aggressive(aggressiveness=aggressiveness)
    opp = get(opponent_name)
    wins = 0
    score_self = 0
    score_opp = 0
    for g in range(games):
        if g % 2 == 0:
            seats = [strat, opp, strat, opp]
            team_self = 0
        else:
            seats = [opp, strat, opp, strat]
            team_self = 1
        gr = play_game(seats)
        if gr.winner == team_self:
            wins += 1
        score_self += gr.team_scores[team_self]
        score_opp += gr.team_scores[1 - team_self]
    return SweepPoint(
        value=aggressiveness,
        wins=wins,
        games=games,
        avg_score_self=score_self / games,
        avg_score_opp=score_opp / games,
    )


def bar(frac: float, width: int = 30) -> str:
    n = int(round(frac * width))
    return "#" * n + "." * (width - n)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--vary", choices=["aggressiveness"], default="aggressiveness")
    p.add_argument("--values", type=str, required=True,
                   help="Comma-separated list of values to sweep over.")
    p.add_argument("--opponent", type=str, default="spades-online")
    p.add_argument("--games", type=int, default=30)
    p.add_argument("--seed", type=int, default=0)
    ns = p.parse_args()

    values = [float(v.strip()) for v in ns.values.split(",") if v.strip()]
    print(f"Sweeping {ns.vary} over {values}  vs  {ns.opponent}  ({ns.games} games each)\n")
    results = []
    for v in values:
        pt = run_point(v, ns.opponent, ns.games, seed=ns.seed + int(v * 1000))
        results.append(pt)
        lo, hi = wilson_ci(pt.wins, pt.games)
        rate = pt.wins / pt.games
        print(
            f"  {ns.vary}={v:<5}  "
            f"win {pt.wins:>3}/{pt.games}  ({100*rate:5.1f}% [{100*lo:4.1f},{100*hi:4.1f}])  "
            f"score {pt.avg_score_self:>6.0f} vs {pt.avg_score_opp:>6.0f}  "
            f"[{bar(rate)}]"
        )

    best = max(results, key=lambda r: r.wins)
    print(f"\n  best: {ns.vary}={best.value}  ({100*best.wins/best.games:.1f}% win rate)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
