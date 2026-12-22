"""Classify smart_play's LEADING decisions by bucket, and measure outcome per bucket.

Runs adaptive-v11 (v7 bid + smart_play) at seats {0,2} vs adaptive-v7 at {1,3}
across DEV seeds. Instruments smart_play._lead_decision to log the bucket
chosen on every lead. After each hand, replays the trick trace to find out
whether smart_play's team won that trick.

Buckets (defined by which branch of _lead_decision fires):
    attack_nil_high   : active opp-nil, led K/A in a non-spade they hold
    attack_nil_fallback: active opp-nil, led highest non-spade (no K/A available)
    guaranteed_winner : led a lowest guaranteed winner
    partner_nil_high  : partner nilled, led highest non-spade
    default_low_lead  : default low-from-long-non-spade
    only_spades       : forced to lead spades (no alternatives)

Output: per-bucket count + trick-win-rate. Also per-bucket mean team bags
contribution on the hand (bagging is where I expect smart_play to leak).
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from dataclasses import dataclass, field

# Import strategies (and its side-effect adaptive registration) BEFORE
# we touch smart_play, so the v11/v12/v13 registration is complete.
import strategies  # noqa: F401
from strategies import get, PlayContext

import smart_play
from smart_play import _lead_decision as _orig_lead
from spades import RANK_VAL, Card
from engine import play_game
import seeds as seed_mod


LEAD_LOG: list[dict] = []


def _instrumented_lead(ctx: PlayContext, legal, voids, seen, active_nil_opps,
                       partner_active_nil, lowest, highest,
                       fix_guaranteed: bool = False,
                       fix_partner_nil: bool = False) -> Card:
    """Mirrors the branching of _lead_decision to tag the bucket, then
    returns the actual card by calling the original."""
    card = _orig_lead(ctx, legal, voids, seen, active_nil_opps,
                      partner_active_nil, lowest, highest,
                      fix_guaranteed=fix_guaranteed,
                      fix_partner_nil=fix_partner_nil)

    # Replicate the decision logic *only* to determine which branch fired.
    bucket = "default_low_lead"
    non_spades = [c for c in legal if c.suit != "S"]
    next_opp = (ctx.player_idx + 1) % 4
    from smart_play import _opp_known_holds_suit  # noqa: F401
    from spades import can_win_suit

    from smart_play import _void_guarded_winner
    if active_nil_opps:
        nil_opp = active_nil_opps[0]
        found_high = False
        for suit in ("C", "D", "H"):
            if suit in voids[nil_opp]:
                continue
            if seen[suit] >= 13:
                continue
            my_in_suit = sorted([c for c in legal if c.suit == suit],
                                key=lambda c: -c.val)
            if my_in_suit and my_in_suit[0].val >= RANK_VAL["K"]:
                found_high = True
                break
        bucket = "attack_nil_high" if found_high else "attack_nil_fallback"
    else:
        if fix_guaranteed:
            guaranteed = [c for c in legal if _void_guarded_winner(c, ctx, voids)]
        else:
            guaranteed = [c for c in legal
                          if c.suit != "S"
                          and can_win_suit(c, ctx.hand, ctx.played_cards)]
        if guaranteed:
            bucket = "guaranteed_winner"
        elif partner_active_nil and non_spades:
            bucket = "partner_nil_high"
        elif non_spades:
            bucket = "default_low_lead"
        else:
            bucket = "only_spades"

    LEAD_LOG.append({
        "seat": ctx.player_idx,
        "card": str(card),
        "bucket": bucket,
        "hand_sig": tuple(sorted(str(c) for c in ctx.hand)),  # for matching
        "trick_num": len(ctx.past_tricks),
    })
    return card


# Monkey-patch. Done via a wrapper so the candidate's flag choice (encoded
# in the Strategy's play function closure) is passed through.
import functools


def _patch_for_variant(fix_guaranteed: bool, fix_partner_nil: bool):
    smart_play._lead_decision = functools.partial(
        _instrumented_lead,
        fix_guaranteed=fix_guaranteed,
        fix_partner_nil=fix_partner_nil,
    )


_patch_for_variant(False, False)


@dataclass
class BucketStats:
    leads: int = 0
    tricks_won: int = 0
    tricks_lost: int = 0
    cards_sample: list[str] = field(default_factory=list)

    def win_rate(self) -> float:
        tot = self.tricks_won + self.tricks_lost
        return self.tricks_won / tot if tot else 0.0


_CANDIDATE_FLAGS = {
    "adaptive-v11": (False, False),
    "adaptive-v11a": (True, False),
    "adaptive-v11b": (False, True),
    "adaptive-v11ab": (True, True),
    "adaptive-v12": (False, False),
}


def run(n_games: int, candidate: str, opponent: str):
    flags = _CANDIDATE_FLAGS.get(candidate, (False, False))
    _patch_for_variant(*flags)
    c = get(candidate)
    o = get(opponent)
    stats: dict[str, BucketStats] = defaultdict(BucketStats)

    for i, seed in enumerate(seed_mod.dev(n_games)):
        LEAD_LOG.clear()
        if i % 2 == 0:
            seats = [c, o, c, o]
            cand_seats = {0, 2}
        else:
            seats = [o, c, o, c]
            cand_seats = {1, 3}

        gr = play_game(seats, seed=seed, trace=True)

        # Walk the trace: for each trick in each hand, if leader is a
        # candidate seat, pop the next matching LEAD_LOG entry.
        log_iter = iter(LEAD_LOG)
        for h in gr.hands:
            if not h.tricks:
                continue
            for trick in h.tricks:
                leader = trick["leader"]
                winner = trick["winner"]
                if leader not in cand_seats:
                    continue
                try:
                    entry = next(log_iter)
                except StopIteration:
                    break
                bucket = entry["bucket"]
                s = stats[bucket]
                s.leads += 1
                if winner in cand_seats:
                    s.tricks_won += 1
                else:
                    s.tricks_lost += 1
                if len(s.cards_sample) < 5:
                    s.cards_sample.append(entry["card"])

    print(f"\nClassifier: {candidate} (seats candidate) vs {opponent}  "
          f"— {n_games} dev games\n")
    print(f"{'bucket':<22}  {'leads':>7}  {'trick W%':>9}  sample cards")
    print("-" * 68)
    total_leads = sum(s.leads for s in stats.values())
    total_wins = sum(s.tricks_won for s in stats.values())
    total_losses = sum(s.tricks_lost for s in stats.values())
    for name, s in sorted(stats.items(), key=lambda kv: -kv[1].leads):
        print(f"{name:<22}  {s.leads:>7}  {100*s.win_rate():>8.1f}%  "
              f"{','.join(s.cards_sample[:5])}")
    print("-" * 68)
    overall_win = total_wins / max(1, total_wins + total_losses)
    print(f"{'ALL':<22}  {total_leads:>7}  {100*overall_win:>8.1f}%  "
          f"({total_wins}W / {total_losses}L)")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=200)
    p.add_argument("--candidate", default="adaptive-v11")
    p.add_argument("--opponent", default="adaptive-v7")
    ns = p.parse_args()
    run(ns.n, ns.candidate, ns.opponent)
    return 0


if __name__ == "__main__":
    sys.exit(main())
