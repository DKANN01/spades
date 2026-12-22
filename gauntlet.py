"""Multi-opponent gauntlet for shipping-gate evaluation.

Runs a candidate strategy against several opponents on a FIXED seed list.
Alternates sides across pairs of seeds (seat swap) to cancel dealing luck.
Reports Wilson 95% CI on win rate per matchup.

Usage:
    python3 gauntlet.py <candidate> --dev [--n 200]
    python3 gauntlet.py <candidate> --test [--n 500]   # held-out
    python3 gauntlet.py <candidate> --dev --vs adaptive-v7 spades-online random
"""
from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass

from engine import play_game
from strategies import get
import seeds as seed_mod


DEFAULT_OPPONENTS = ["adaptive-v7", "spades-online", "random"]


@dataclass
class Result:
    opponent: str
    wins: int = 0
    losses: int = 0
    ties: int = 0

    @property
    def games(self) -> int:
        return self.wins + self.losses + self.ties

    @property
    def win_rate(self) -> float:
        return self.wins / self.games if self.games else 0.0

    @property
    def wilson_ci(self) -> tuple[float, float]:
        """95% Wilson CI for win rate, ignoring ties in the denominator."""
        n = self.wins + self.losses
        if n == 0:
            return (0.0, 0.0)
        z = 1.96
        p = self.wins / n
        denom = 1 + z * z / n
        center = (p + z * z / (2 * n)) / denom
        margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
        return (max(0.0, center - margin), min(1.0, center + margin))


def run_vs(candidate_name: str, opponent_name: str, seeds: list[int]) -> Result:
    c = get(candidate_name)
    o = get(opponent_name)
    r = Result(opponent=opponent_name)
    for i, s in enumerate(seeds):
        if i % 2 == 0:
            seats = [c, o, c, o]      # candidate = team 0
            cand_team = 0
        else:
            seats = [o, c, o, c]      # swap
            cand_team = 1
        gr = play_game(seats, seed=s)
        if gr.winner == cand_team:
            r.wins += 1
        elif gr.winner == (1 - cand_team):
            r.losses += 1
        else:
            r.ties += 1
    return r


def fmt_pct(x: float) -> str:
    return f"{100 * x:5.1f}%"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("candidate")
    grp = p.add_mutually_exclusive_group(required=True)
    grp.add_argument("--dev", action="store_true", help="Use DEV seeds (iterate freely).")
    grp.add_argument("--test", action="store_true", help="Use TEST seeds (held-out).")
    p.add_argument("--n", type=int, default=None, help="Limit to first N seeds.")
    p.add_argument("--vs", nargs="+", default=None, help="Opponents (default: gauntlet set).")
    ns = p.parse_args()

    seeds = seed_mod.dev(ns.n) if ns.dev else seed_mod.test(ns.n)
    label = "DEV" if ns.dev else "TEST"
    if ns.test:
        print("!!! Using TEST seeds — do NOT tune on these numbers. !!!")

    opps = ns.vs or DEFAULT_OPPONENTS

    print(f"\nGauntlet: {ns.candidate}   ({label}, {len(seeds)} games per matchup)")
    print("-" * 68)
    print(f"{'opponent':<24}  {'W-L-T':<14}  {'win%':<8}  {'95% CI':<16}")
    print("-" * 68)

    pass_all = True
    for opp in opps:
        r = run_vs(ns.candidate, opp, seeds)
        lo, hi = r.wilson_ci
        wl = f"{r.wins}-{r.losses}-{r.ties}"
        print(f"{opp:<24}  {wl:<14}  {fmt_pct(r.win_rate):<8}  [{fmt_pct(lo)},{fmt_pct(hi)}]")
        # A matchup "passes" only if 95% CI lower bound > 50% (clear edge).
        if lo <= 0.5:
            pass_all = False

    print("-" * 68)
    print("PASS (CI > 50% vs all opponents)" if pass_all else "NOT a clear win vs all opponents.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
