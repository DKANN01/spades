"""2-D sweep over adaptive-v7's (center, slope) knobs vs a fixed opponent."""
from __future__ import annotations

import argparse
import random
import sys

from engine import play_game
from strategies import get
from adaptive import make_adaptive_v7


def run_cell(center: float, slope: float, opp_name: str, games: int, seed: int) -> float:
    random.seed(seed)
    me = make_adaptive_v7(center=center, slope=slope)
    opp = get(opp_name)
    wins = 0
    for g in range(games):
        if g % 2 == 0:
            seats = [me, opp, me, opp]
            team_self = 0
        else:
            seats = [opp, me, opp, me]
            team_self = 1
        gr = play_game(seats)
        if gr.winner == team_self:
            wins += 1
    return wins / games


def heat(frac: float) -> str:
    if frac < 0.55:
        return "\033[31m"
    if frac < 0.65:
        return "\033[33m"
    if frac < 0.75:
        return "\033[92m"
    return "\033[32;1m"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--centers", type=str, default="0.70,0.74,0.78,0.82,0.86")
    p.add_argument("--slopes", type=str, default="0.00,0.03,0.06,0.09,0.12")
    p.add_argument("--opp", default="spades-online")
    p.add_argument("--games", type=int, default=40)
    p.add_argument("--seed", type=int, default=0)
    ns = p.parse_args()

    centers = [float(x) for x in ns.centers.split(",")]
    slopes = [float(x) for x in ns.slopes.split(",")]
    RESET = "\033[0m"

    print(f"Sweep: adaptive-v7 vs {ns.opp}, {ns.games} games/cell")
    print(f"centers (rows, high-low): {centers}")
    print(f"slopes (cols):            {slopes}\n")

    header = "  center\\slope |" + " ".join(f"{s:>7.2f}" for s in slopes)
    print(header)
    print("  " + "-" * (len(header) - 2))

    best = (-1.0, None, None)
    for ci, c in enumerate(reversed(centers)):
        cells = []
        for si, s in enumerate(slopes):
            seed = ns.seed + ci * 100 + si
            wr = run_cell(c, s, ns.opp, ns.games, seed)
            cells.append(f"{heat(wr)}{100*wr:>6.1f}%{RESET}")
            if wr > best[0]:
                best = (wr, c, s)
        print(f"  {c:>12.2f} |" + " ".join(cells))
    print(f"\n  best: center={best[1]}, slope={best[2]}  -> {100*best[0]:.1f}% win rate")
    return 0


if __name__ == "__main__":
    sys.exit(main())
