"""Pretty-print a saved game trace.

Usage:
    python3 replay.py traces/game_017_margin40.json [--hand N]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


SUIT_SYMBOL = {"C": "\u2663", "D": "\u2666", "H": "\u2665", "S": "\u2660"}
SUIT_COLOR = {"H": "\033[31m", "D": "\033[31m", "C": "\033[97m", "S": "\033[97m"}
RESET = "\033[0m"


def color_card(card_str: str) -> str:
    """Convert e.g. 'AH' or 'A♥' to a colored rendering."""
    if not card_str:
        return card_str
    # card_str from the engine is like "A♥" (rank + unicode suit).
    rank = card_str[:-1]
    suit_sym = card_str[-1]
    inv = {v: k for k, v in SUIT_SYMBOL.items()}
    suit = inv.get(suit_sym, "S")
    return f"{SUIT_COLOR[suit]}{rank}{suit_sym}{RESET}"


def seat_name(seats: list[str], pid: int) -> str:
    return f"seat{pid}({seats[pid]})"


def print_hand(hand_data: dict, seats: list[str], hand_num: int) -> None:
    print(f"\n{'='*60}")
    print(f"  Hand {hand_num}   dealer: {seat_name(seats, hand_data['dealer'])}")
    print(f"{'='*60}")
    if hand_data.get("starting_hands"):
        print("  Starting hands:")
        for p in range(4):
            cards = " ".join(color_card(c) for c in hand_data["starting_hands"][p])
            print(f"    {seat_name(seats, p):<30} {cards}")
    print("\n  Bids:")
    for p in range(4):
        blind = " BLIND" if hand_data["blinds"][p] else ""
        print(f"    {seat_name(seats, p):<30} {hand_data['bids'][p]}{blind}")
    if hand_data.get("tricks"):
        print("\n  Tricks:")
        for i, t in enumerate(hand_data["tricks"], 1):
            plays_fmt = " ".join(
                f"{seat_name(seats, pid)}:{color_card(c)}" for pid, c in t["plays"]
            )
            win = seat_name(seats, t["winner"])
            print(f"    {i:>2}. [lead={seat_name(seats, t['leader'])}] {plays_fmt}  -> {win}")
    print("\n  Tricks won:", hand_data["tricks_won"])
    print("  Team delta:", hand_data["team_delta"])
    print("  Team bags after:", hand_data["team_bags_after"])


def main() -> int:
    p = argparse.ArgumentParser(description="Replay a saved game trace.")
    p.add_argument("path", type=Path)
    p.add_argument("--hand", type=int, default=None, help="Print only this hand (1-indexed).")
    p.add_argument("--summary", action="store_true", help="Just hand-level summary, no tricks.")
    ns = p.parse_args()

    data = json.loads(ns.path.read_text())
    seats = data["strategy_names"]
    winner = data["winner"]
    winner_name = seats[0] if winner == 0 else seats[1] if winner == 1 else "none"
    print(f"\nGame: team0={seats[0]}/{seats[2]}  vs  team1={seats[1]}/{seats[3]}")
    print(f"Final: {data['team_scores']}   bags: {data['team_bags']}   winner: team{winner} ({winner_name})")
    print(f"Hands played: {len(data['hands'])}")

    if ns.summary:
        print("\nPer-hand:")
        for i, h in enumerate(data["hands"], 1):
            print(f"  {i:>3}. dealer=s{h['dealer']} bids={h['bids']} tricks={h['tricks_won']} delta={h['team_delta']}")
        return 0

    for i, h in enumerate(data["hands"], 1):
        if ns.hand is not None and i != ns.hand:
            continue
        print_hand(h, seats, i)
    return 0


if __name__ == "__main__":
    sys.exit(main())
