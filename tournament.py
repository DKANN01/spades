"""Run matchups between two Spades strategies.

Usage:
    python3 tournament.py <A> vs <B> [--games N] [--seed S]
    python3 tournament.py --list

Team layout: strategy A sits at seats 0 & 2 (team 0), B at seats 1 & 3 (team 1).
With --swap, the seats are swapped and aggregated, which cancels dealing luck.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from engine import play_game, GameResult, game_to_dict
from strategies import REGISTRY, get, list_names


@dataclass
class SideStats:
    name: str
    wins: int = 0
    total_score: int = 0
    n_bids: int = 0
    n_bids_made: int = 0  # team-level made/set, counted per hand
    n_nils: int = 0
    n_nils_made: int = 0
    n_blind: int = 0
    n_blind_made: int = 0
    total_bags: int = 0
    total_tricks_bid: int = 0
    total_tricks_taken: int = 0


def _tally_hand(side_a: SideStats, side_b: SideStats, hand, team_a: int) -> None:
    """Accumulate per-seat bid/trick stats for one hand."""
    team_b = 1 - team_a
    for seat in range(4):
        side = side_a if (seat % 2) == team_a else side_b
        # Seats: team 0 = {0,2}, team 1 = {1,3}. seat%2 picks that team.
        bid = hand.bids[seat]
        blind = hand.blinds[seat]
        tricks = hand.tricks_won[seat]
        side.total_tricks_bid += bid
        side.total_tricks_taken += tricks
        if bid == 0:
            side.n_nils += 1
            if tricks == 0:
                side.n_nils_made += 1
            if blind:
                side.n_blind += 1
                if tricks == 0:
                    side.n_blind_made += 1
        else:
            side.n_bids += 1
            if blind:
                side.n_blind += 1
    # Team contract made? -- recompute from this hand.
    for team, side in ((team_a, side_a), (team_b, side_b)):
        members = [p for p in range(4) if (p % 2) == team]
        contract_bid = sum(hand.bids[p] for p in members if hand.bids[p] > 0)
        contract_trk = sum(hand.tricks_won[p] for p in members if hand.bids[p] > 0)
        made = contract_bid > 0 and contract_trk >= contract_bid
        if contract_bid > 0:
            if made:
                for p in members:
                    if hand.bids[p] > 0 and hand.blinds[p]:
                        side.n_blind_made += 1
        # bags for this team from this hand
        overtricks = max(0, contract_trk - contract_bid) + sum(
            hand.tricks_won[p] for p in members if hand.bids[p] == 0
        )
        side.total_bags += overtricks
        # count the hand's "contract attempt" as one unit for the team
        if contract_bid > 0:
            side.n_bids_made += 1 if made else 0


def run_matchup(
    name_a: str,
    name_b: str,
    games: int,
    seed: Optional[int],
    swap: bool,
    verbose: bool,
    trace_close: Optional[int] = None,
    trace_dir: Optional[Path] = None,
) -> tuple[SideStats, SideStats, int]:
    """If trace_close is set, save a JSON trace for games decided by < that many points."""
    sa = SideStats(name=name_a)
    sb = SideStats(name=name_b)
    if seed is not None:
        random.seed(seed)
    strat_a = get(name_a)
    strat_b = get(name_b)
    total_hands = 0
    want_trace = trace_close is not None
    if want_trace and trace_dir is not None:
        trace_dir.mkdir(parents=True, exist_ok=True)
    for g in range(games):
        a_is_team0 = True if not swap else (g % 2 == 0)
        if a_is_team0:
            seats = [strat_a, strat_b, strat_a, strat_b]
            team_a = 0
        else:
            seats = [strat_b, strat_a, strat_b, strat_a]
            team_a = 1
        gr = play_game(seats, seed=None, trace=want_trace)
        total_hands += gr.n_hands
        if gr.winner == team_a:
            sa.wins += 1
        elif gr.winner == (1 - team_a):
            sb.wins += 1
        sa.total_score += gr.team_scores[team_a]
        sb.total_score += gr.team_scores[1 - team_a]
        for h in gr.hands:
            _tally_hand(sa, sb, h, team_a)
        if want_trace and trace_dir is not None:
            margin = abs(gr.team_scores[0] - gr.team_scores[1])
            if margin < trace_close:
                fn = trace_dir / f"game_{g+1:03d}_margin{margin}.json"
                fn.write_text(json.dumps(game_to_dict(gr), indent=2))
        if verbose:
            print(f"  game {g+1}: {gr.team_scores} (winner={gr.winner}) in {gr.n_hands} hands")
    return sa, sb, total_hands


def pct(a: int, b: int) -> str:
    return f"{100*a/b:5.1f}%" if b else "   n/a"


def _print_side(s: SideStats, hands: int) -> None:
    print(f"  wins:            {s.wins}")
    print(f"  avg final score: {s.total_score / max(1, hands or 1):.1f}  (per game)")
    print(f"  contracts made:  {s.n_bids_made}/{hands}  ({pct(s.n_bids_made, hands)})")
    print(f"  nil made:        {s.n_nils_made}/{s.n_nils}  ({pct(s.n_nils_made, s.n_nils)})")
    print(f"  blind made:      {s.n_blind_made}/{s.n_blind}  ({pct(s.n_blind_made, s.n_blind)})")
    if hands:
        print(f"  avg bid/hand:    {s.total_tricks_bid / (2*hands):.2f} per player")
        print(f"  avg tricks:      {s.total_tricks_taken / (2*hands):.2f} per player")
    print(f"  total bags:      {s.total_bags}")


def report(sa: SideStats, sb: SideStats, games: int, total_hands: int) -> None:
    print("\n========================================")
    print(f"  Matchup: {sa.name}  vs  {sb.name}")
    print(f"  Games: {games}   Total hands: {total_hands}")
    print("========================================")
    print(f"\n[{sa.name}]")
    print(f"  wins:            {sa.wins}/{games}  ({pct(sa.wins, games)})")
    _print_side_rest(sa, total_hands, games)
    print(f"\n[{sb.name}]")
    print(f"  wins:            {sb.wins}/{games}  ({pct(sb.wins, games)})")
    _print_side_rest(sb, total_hands, games)


def _print_side_rest(s: SideStats, hands: int, games: int) -> None:
    print(f"  avg final score: {s.total_score / max(1, games):.1f}")
    print(f"  contracts made:  {s.n_bids_made}/{hands}  ({pct(s.n_bids_made, hands)})")
    print(f"  nil made:        {s.n_nils_made}/{s.n_nils}  ({pct(s.n_nils_made, s.n_nils)})")
    print(f"  blind made:      {s.n_blind_made}/{s.n_blind}  ({pct(s.n_blind_made, s.n_blind)})")
    if hands:
        print(f"  avg bid/player:  {s.total_tricks_bid / (2*hands):.2f}")
        print(f"  avg tricks/plr:  {s.total_tricks_taken / (2*hands):.2f}")
    print(f"  bags/game:       {s.total_bags / max(1, games):.1f}")


def main() -> int:
    p = argparse.ArgumentParser(description="Run Spades strategy matchups.")
    p.add_argument("args", nargs="*", help="<A> vs <B>")
    p.add_argument("--games", type=int, default=50)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--no-swap", action="store_true", help="Do not alternate sides across games.")
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--list", action="store_true", help="List known strategies and exit.")
    p.add_argument("--trace-close", type=int, default=None, metavar="MARGIN",
                   help="Save JSON trace of games decided by < MARGIN points.")
    p.add_argument("--trace-dir", type=Path, default=Path("traces"),
                   help="Directory to write trace JSON files to.")
    ns = p.parse_args()

    if ns.list:
        print("Registered strategies:")
        for n in list_names():
            print(f"  - {n}")
        return 0

    if len(ns.args) != 3 or ns.args[1].lower() != "vs":
        p.error('expected: <A> vs <B>   (e.g. "aggressive vs spades-online")')
    name_a, _, name_b = ns.args
    sa, sb, total_hands = run_matchup(
        name_a, name_b, games=ns.games, seed=ns.seed,
        swap=not ns.no_swap, verbose=ns.verbose,
        trace_close=ns.trace_close, trace_dir=ns.trace_dir,
    )
    report(sa, sb, ns.games, total_hands)
    return 0


if __name__ == "__main__":
    sys.exit(main())
