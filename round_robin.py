"""Round-robin tournament across strategies with Elo ratings.

Every pair plays --games games (half with A at team 0, half at team 1 to
cancel seat luck). Each game is one Elo-rated match.

Usage:
    python3 round_robin.py                       # all registered strategies
    python3 round_robin.py --only aggressive,spades-online,basic --games 40
"""
from __future__ import annotations

import argparse
import math
import random
import sys
from collections import defaultdict
from itertools import combinations

from engine import play_game
from strategies import get, list_names


ELO_START = 1000.0
ELO_K = 32.0


def expected(ra: float, rb: float) -> float:
    return 1.0 / (1.0 + 10 ** ((rb - ra) / 400.0))


def update(ra: float, rb: float, score_a: float) -> tuple[float, float]:
    ea = expected(ra, rb)
    eb = 1 - ea
    return ra + ELO_K * (score_a - ea), rb + ELO_K * ((1 - score_a) - eb)


def play_pair(name_a: str, name_b: str, games: int, seed: int) -> tuple[int, int, int]:
    """Return (wins_a, wins_b, draws)."""
    random.seed(seed)
    sa, sb = get(name_a), get(name_b)
    wa = wb = dr = 0
    for g in range(games):
        if g % 2 == 0:
            seats = [sa, sb, sa, sb]
            team_a = 0
        else:
            seats = [sb, sa, sb, sa]
            team_a = 1
        gr = play_game(seats)
        if gr.winner == team_a:
            wa += 1
        elif gr.winner == (1 - team_a):
            wb += 1
        else:
            dr += 1
    return wa, wb, dr


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--only", type=str, default=None,
                   help="Comma-separated subset of strategies.")
    p.add_argument("--games", type=int, default=20,
                   help="Games per pair.")
    p.add_argument("--seed", type=int, default=0)
    ns = p.parse_args()

    if ns.only:
        names = [n.strip() for n in ns.only.split(",") if n.strip()]
    else:
        names = list_names()

    for n in names:
        get(n)  # validate

    elo = {n: ELO_START for n in names}
    wins = defaultdict(int)
    losses = defaultdict(int)
    draws = defaultdict(int)
    headtohead: dict[tuple[str, str], tuple[int, int, int]] = {}

    print(f"Round-robin: {len(names)} strategies, {ns.games} games per pair")
    print(f"Strategies: {names}\n")

    pairs = list(combinations(names, 2))
    for i, (a, b) in enumerate(pairs, 1):
        wa, wb, dr = play_pair(a, b, ns.games, seed=ns.seed + i * 1000)
        headtohead[(a, b)] = (wa, wb, dr)
        wins[a] += wa; losses[a] += wb; draws[a] += dr
        wins[b] += wb; losses[b] += wa; draws[b] += dr
        # Elo update, one unit per game (draw = 0.5).
        ra, rb = elo[a], elo[b]
        for _ in range(wa):
            ra, rb = update(ra, rb, 1.0)
        for _ in range(wb):
            ra, rb = update(ra, rb, 0.0)
        for _ in range(dr):
            ra, rb = update(ra, rb, 0.5)
        elo[a], elo[b] = ra, rb
        print(f"  {a:>24} vs {b:<24}  {wa}-{wb}" + (f"-{dr}" if dr else ""))

    ranked = sorted(names, key=lambda n: -elo[n])
    print("\n" + "=" * 60)
    print(f"  {'rank':<4} {'strategy':<24} {'Elo':>6}  {'W':>3} {'L':>3} {'D':>3}  winrate")
    print("=" * 60)
    for i, n in enumerate(ranked, 1):
        total = wins[n] + losses[n] + draws[n]
        wr = (wins[n] + 0.5 * draws[n]) / total if total else 0.0
        print(f"  {i:<4} {n:<24} {elo[n]:6.0f}  {wins[n]:>3} {losses[n]:>3} {draws[n]:>3}  {100*wr:5.1f}%")

    # Head-to-head grid
    print("\nHead-to-head wins (row vs column):")
    print("  " + " " * 24 + " ".join(f"{n[:8]:>9}" for n in ranked))
    for a in ranked:
        row = [f"  {a[:24]:<24}"]
        for b in ranked:
            if a == b:
                row.append(f"{'--':>9}")
            else:
                key = (a, b) if (a, b) in headtohead else (b, a)
                wa, wb, _ = headtohead[key]
                w = wa if key == (a, b) else wb
                l = wb if key == (a, b) else wa
                row.append(f"{w}-{l}".rjust(9))
        print(" ".join(row))
    return 0


if __name__ == "__main__":
    sys.exit(main())
