"""Decision-level diff between two strategies.

Replays the same hands twice -- once with strategy A at every seat, once
with B -- using the same deck seed. Reports hands where they diverge
(different bids, or different cards played in the same position).

Usage:
    python3 diff.py aggressive aggressive-ev --hands 50
    python3 diff.py aggressive basic --hands 20 --show-plays
"""
from __future__ import annotations

import argparse
import random
import sys
from typing import Optional

from spades import (
    Card,
    PARTNER,
    TEAM_OF,
    DEFAULT_SETTINGS,
    new_deck,
    sort_hand,
    legal_cards,
    _winning_card,
)
from strategies import get
from engine import play_hand, GameResult


SUIT_SYMBOL = {"C": "\u2663", "D": "\u2666", "H": "\u2665", "S": "\u2660"}
SUIT_COLOR = {"H": "\033[31m", "D": "\033[31m", "C": "\033[97m", "S": "\033[97m"}
RESET = "\033[0m"


def color_card(c: Card) -> str:
    return f"{SUIT_COLOR[c.suit]}{c}{RESET}"


def deal(seed: int) -> list[list[Card]]:
    random.seed(seed)
    deck = new_deck()
    random.shuffle(deck)
    return [sort_hand(deck[i * 13:(i + 1) * 13]) for i in range(4)]


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("a")
    p.add_argument("b")
    p.add_argument("--hands", type=int, default=50)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--show-plays", action="store_true",
                   help="Show play-level divergences, not just bids.")
    ns = p.parse_args()

    strat_a = get(ns.a)
    strat_b = get(ns.b)
    rules = DEFAULT_SETTINGS["rules"]

    bid_diffs = 0
    nil_diffs = 0  # one picks nil, the other doesn't
    bid_mag_sum = 0
    play_diff_hands = 0
    total_plays_diff = 0

    print(f"Diffing {ns.a}  vs  {ns.b}  over {ns.hands} hands\n")

    for h in range(ns.hands):
        base_seed = ns.seed * 10_000 + h
        # Same initial deal for both.
        hands_a = deal(base_seed)
        hands_b = [list(h) for h in hands_a]

        # Replay with A at every seat, then B at every seat, with the same
        # random-stream seed inside play_hand so comparisons are apples-to-apples.
        team_scores = [0, 0]
        team_bags = [0, 0]
        seats_a = [strat_a] * 4
        seats_b = [strat_b] * 4

        random.seed(base_seed + 1)
        random.shuffle([0])  # advance state once to keep seeds distinct from deal
        state_before = random.getstate()

        # The engine calls random.shuffle inside play_hand, so we can't share
        # the exact deck. Monkey-patch: give play_hand a pre-dealt hand via
        # temporarily replacing random.shuffle? Simpler: re-seed and the
        # shuffled deck will match between runs.
        random.seed(base_seed)
        hr_a = play_hand(seats_a, dealer=0, team_scores=[0, 0], team_bags=[0, 0], rules=rules, trace=True)
        random.seed(base_seed)
        hr_b = play_hand(seats_b, dealer=0, team_scores=[0, 0], team_bags=[0, 0], rules=rules, trace=True)

        # Bids
        diffs_here = [seat for seat in range(4) if hr_a.bids[seat] != hr_b.bids[seat]]
        nil_diffs_here = [
            seat for seat in range(4)
            if (hr_a.bids[seat] == 0) != (hr_b.bids[seat] == 0)
        ]

        if diffs_here:
            bid_diffs += 1
            if nil_diffs_here:
                nil_diffs += 1
            bid_mag_sum += sum(abs(hr_a.bids[s] - hr_b.bids[s]) for s in diffs_here)
            print(f"Hand {h+1:>3}: bid diff at seats {diffs_here}")
            print(f"           {ns.a:<24} bids: {hr_a.bids}")
            print(f"           {ns.b:<24} bids: {hr_b.bids}")
            if hr_a.starting_hands:
                print(f"           seat0 hand: " +
                      " ".join(color_card(c) for c in hands_a[0]))

        # Plays (optional)
        if ns.show_plays and hr_a.tricks and hr_b.tricks:
            diffs_in_plays = 0
            for i, (ta, tb) in enumerate(zip(hr_a.tricks, hr_b.tricks)):
                for (pa, ca), (pb, cb) in zip(ta["plays"], tb["plays"]):
                    if ca != cb:
                        diffs_in_plays += 1
                        if diffs_in_plays <= 3 and diffs_here == []:
                            print(f"Hand {h+1:>3}: trick {i+1} play diff at seat {pa}: {ca} vs {cb}")
            if diffs_in_plays:
                play_diff_hands += 1
                total_plays_diff += diffs_in_plays

    print(f"\n{'='*50}")
    print(f"Hands with bid divergence:    {bid_diffs}/{ns.hands}  ({100*bid_diffs/ns.hands:.1f}%)")
    print(f"  of those, nil/non-nil diff: {nil_diffs}")
    print(f"  avg bid magnitude diff:     {bid_mag_sum / max(1, bid_diffs):.2f}")
    if ns.show_plays:
        print(f"Hands with play divergence:   {play_diff_hands}/{ns.hands}")
        print(f"  total diverging plays:      {total_plays_diff}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
