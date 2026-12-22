"""2-D parameter sweep: heatmap of win rate over two knobs.

Example:
    python3 sweep2d.py \
        --x nil_danger_cap     --x-values 1,2,3,4 \
        --y aggressiveness     --y-values 0.3,0.6,1.0,1.5 \
        --opponent spades-online --games 20

Any key in tunable.AGGRESSIVE_DEFAULTS can be an axis.
"""
from __future__ import annotations

import argparse
import random
import sys

from engine import play_game
from strategies import make_aggressive, get


def _parse_values(s: str) -> list[float]:
    out = []
    for v in s.split(","):
        v = v.strip()
        if not v:
            continue
        try:
            fv = float(v)
            out.append(int(fv) if fv.is_integer() else fv)
        except ValueError:
            pass
    return out


def run_cell(x_name: str, x_val, y_name: str, y_val, opponent: str, games: int, seed: int) -> float:
    random.seed(seed)
    params = {x_name: x_val, y_name: y_val}
    strat = make_aggressive(**params)
    opp = get(opponent)
    wins = 0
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
    return wins / games


def heat_cell(frac: float) -> str:
    # 5-level shading.
    if frac < 0.2:
        return "\033[90m"
    if frac < 0.4:
        return "\033[31m"
    if frac < 0.55:
        return "\033[33m"
    if frac < 0.7:
        return "\033[92m"
    return "\033[32;1m"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--x", required=True)
    p.add_argument("--x-values", required=True)
    p.add_argument("--y", required=True)
    p.add_argument("--y-values", required=True)
    p.add_argument("--opponent", default="spades-online")
    p.add_argument("--games", type=int, default=20)
    p.add_argument("--seed", type=int, default=0)
    ns = p.parse_args()

    xs = _parse_values(ns.x_values)
    ys = _parse_values(ns.y_values)
    RESET = "\033[0m"

    print(f"2-D sweep: x={ns.x} over {xs}, y={ns.y} over {ys}")
    print(f"           opponent={ns.opponent}, {ns.games} games/cell\n")

    grid: list[list[float]] = []
    # Print y high → low so the heatmap reads like a plot.
    header = f"  {ns.y} \\ {ns.x} |" + " ".join(f"{x:>7}" for x in xs)
    print(header)
    print("  " + "-" * (len(header) - 2))
    for yi, y in enumerate(reversed(ys)):
        row = []
        cells = []
        for xi, x in enumerate(xs):
            seed = ns.seed + 1000 * (yi + 1) + xi
            wr = run_cell(ns.x, x, ns.y, y, ns.opponent, ns.games, seed)
            row.append(wr)
            cells.append(f"{heat_cell(wr)}{100*wr:>6.1f}%{RESET}")
        grid.append(row)
        print(f"  {y:>7} |" + " ".join(cells))

    best_val = -1.0
    best_x = best_y = None
    for yi, y in enumerate(reversed(ys)):
        for xi, x in enumerate(xs):
            if grid[yi][xi] > best_val:
                best_val = grid[yi][xi]
                best_x, best_y = x, y
    print(f"\n  best: {ns.x}={best_x}, {ns.y}={best_y}  -> {100*best_val:.1f}% win rate")
    return 0


if __name__ == "__main__":
    sys.exit(main())
