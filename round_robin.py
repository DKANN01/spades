"""Round-robin tournament across strategies with Bradley-Terry ratings.

Every pair plays --games games (seats swapped game-by-game to cancel seat
luck). The full head-to-head W/L matrix is fit by MLE under the
Bradley-Terry model:

    P(i beats j) = pi_i / (pi_i + pi_j)

using the Zermelo/MM iteration (see Hunter 2004 "MM algorithms for
generalized Bradley-Terry models"). Results are:
  - order-independent (MLE doesn't care what order pairs were played in),
  - K-factor-free (no hyperparameter),
  - expressed as 400 * log10(pi_i) and centered at 1000, so the numbers
    read on the same scale as chess Elo.

Draws count as half a win to each side.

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


def fit_bradley_terry(
    names: list[str],
    wins_matrix: dict[tuple[str, str], float],
    max_iters: int = 2000,
    tol: float = 1e-8,
) -> dict[str, float]:
    """Fit Bradley-Terry via MM iteration.

    wins_matrix[(i, j)] = effective wins of i over j (draws split 0.5/0.5).
    Returns pi_i (positive strengths), normalized so geometric mean is 1.

    A player who wins every game or loses every game has an unbounded MLE;
    we guard by adding a tiny pseudo-count (1e-3 wins each way) between
    every distinct pair.
    """
    n = len(names)
    idx = {nm: i for i, nm in enumerate(names)}
    # Build W[i][j] with pseudo-counts for stability.
    W = [[0.0] * n for _ in range(n)]
    for (a, b), w in wins_matrix.items():
        ia, ib = idx[a], idx[b]
        W[ia][ib] += w
    # Smoothing: 0.001 of a win in each direction for every played pair.
    played = set()
    for (a, b) in wins_matrix:
        ia, ib = sorted((idx[a], idx[b]))
        played.add((ia, ib))
    for ia, ib in played:
        W[ia][ib] += 1e-3
        W[ib][ia] += 1e-3

    total_wins = [sum(W[i]) for i in range(n)]
    pi = [1.0] * n

    for _it in range(max_iters):
        new_pi = [0.0] * n
        for i in range(n):
            denom = 0.0
            for j in range(n):
                if i == j:
                    continue
                nij = W[i][j] + W[j][i]
                if nij == 0:
                    continue
                denom += nij / (pi[i] + pi[j])
            new_pi[i] = total_wins[i] / denom if denom > 0 else pi[i]
        # Normalize: geometric mean = 1.
        log_mean = sum(math.log(x) for x in new_pi) / n
        scale = math.exp(-log_mean)
        new_pi = [x * scale for x in new_pi]
        # Convergence check (max relative change).
        delta = max(abs(new_pi[i] - pi[i]) / max(pi[i], 1e-12) for i in range(n))
        pi = new_pi
        if delta < tol:
            break
    return {names[i]: pi[i] for i in range(n)}


def bt_to_elo_scale(pi: dict[str, float], center: float = 1000.0) -> dict[str, float]:
    """Convert BT strengths to a 400*log10 scale centered at `center`."""
    logs = {n: 400 * math.log10(v) for n, v in pi.items()}
    mean = sum(logs.values()) / len(logs)
    return {n: center + (v - mean) for n, v in logs.items()}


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
        get(n)

    wins = defaultdict(int)
    losses = defaultdict(int)
    draws = defaultdict(int)
    headtohead: dict[tuple[str, str], tuple[int, int, int]] = {}
    # For BT: effective wins (draws split 0.5 each).
    bt_wins: dict[tuple[str, str], float] = {}

    print(f"Round-robin: {len(names)} strategies, {ns.games} games per pair")
    print(f"Strategies: {names}\n")

    pairs = list(combinations(names, 2))
    for i, (a, b) in enumerate(pairs, 1):
        wa, wb, dr = play_pair(a, b, ns.games, seed=ns.seed + i * 1000)
        headtohead[(a, b)] = (wa, wb, dr)
        wins[a] += wa; losses[a] += wb; draws[a] += dr
        wins[b] += wb; losses[b] += wa; draws[b] += dr
        bt_wins[(a, b)] = wa + 0.5 * dr
        bt_wins[(b, a)] = wb + 0.5 * dr
        print(f"  {a:>24} vs {b:<24}  {wa}-{wb}" + (f"-{dr}" if dr else ""))

    pi = fit_bradley_terry(names, bt_wins)
    rating = bt_to_elo_scale(pi)

    ranked = sorted(names, key=lambda n: -rating[n])
    print("\n" + "=" * 70)
    print(f"  {'rank':<4} {'strategy':<24} {'rating':>7}  {'pi':>7}  {'W':>3} {'L':>3} {'D':>3}  winrate")
    print("=" * 70)
    for i, n in enumerate(ranked, 1):
        total = wins[n] + losses[n] + draws[n]
        wr = (wins[n] + 0.5 * draws[n]) / total if total else 0.0
        print(f"  {i:<4} {n:<24} {rating[n]:7.0f}  {pi[n]:7.3f}  "
              f"{wins[n]:>3} {losses[n]:>3} {draws[n]:>3}  {100*wr:5.1f}%")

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

    # Model-predicted win rates (sanity check).
    print("\nBT-predicted P(row beats column):")
    print("  " + " " * 24 + " ".join(f"{n[:8]:>9}" for n in ranked))
    for a in ranked:
        row = [f"  {a[:24]:<24}"]
        for b in ranked:
            if a == b:
                row.append(f"{'--':>9}")
            else:
                prob = pi[a] / (pi[a] + pi[b])
                row.append(f"{100*prob:7.1f}%")
        print(" ".join(row))
    return 0


if __name__ == "__main__":
    sys.exit(main())
