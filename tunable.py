"""Tunable aggressive bidding + EV-based nil decision.

Reimplements the aggressive bidder from spades.ai_bid with every magic
number exposed as a parameter, so sweeps and 2-D grids can explore them.
Also provides nil_success_prob(hand), a hand-crafted probability model
used by nil_mode="ev".
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Optional

from spades import Card, RANK_VAL, estimate_tricks


# Defaults match the original hardcoded values in spades.ai_bid.
AGGRESSIVE_DEFAULTS: dict = {
    "aggressiveness": 1.0,
    "nil_danger_cap": 3,           # danger<=cap allowed to nil (normal)
    "nil_danger_cap_behind": 4,    # when team behind >= behind_threshold
    "behind_threshold_nil": 100,
    "nil_probs": [0.8, 0.55, 0.35, 0.2],  # danger<=1, <=2, <=3, else
    "blind_prob_b100": 0.35,
    "blind_blind_nil_prob_b100": 0.25,
    "blind_prob_b50": 0.18,
    "blind_prob_base": 0.04,
    "blind_blind_nil_prob_base": 0.15,
    "partner_shade_threshold": 5,  # if partner bid >= this, I bid one less
    "partner_shade_amount": 1,
    "partner_nil_floor": 3,        # when partner nilled, my bid floor
    "nil_mode": "legacy",          # "legacy" | "ev"
    "nil_ev_threshold": 0.60,      # for ev mode: nil iff P(success) >= this
    "difficulty_noise": 0.0,
}


def _danger(hand: list[Card]) -> int:
    """Danger score for a nil bid. Lower = safer. Mirrors spades.ai_bid."""
    spades = [c for c in hand if c.suit == "S"]
    n_sp = len(spades)
    hi_sp = max((c.val for c in spades), default=-1)
    d = 0
    if hi_sp >= RANK_VAL["A"]:
        d += 4
    elif hi_sp >= RANK_VAL["Q"]:
        d += 2
    elif hi_sp == RANK_VAL["J"]:
        d += 1
    if n_sp >= 5:
        d += 3
    elif n_sp == 4:
        d += 1
    for s in ("C", "D", "H"):
        off = sorted([c for c in hand if c.suit == s], key=lambda c: -c.val)
        if not off:
            continue
        if off[0].rank == "A":
            d += 2 if len(off) <= 2 else 1
        elif off[0].rank == "K":
            d += 1 if len(off) <= 1 else 0
        if len(off) == 1 and off[0].val >= RANK_VAL["T"]:
            d += 1
    return d


def nil_success_prob(hand: list[Card]) -> float:
    """Heuristic P(nil succeeds) given the hand. Range [0, 1]."""
    p = 0.95
    spades = [c for c in hand if c.suit == "S"]
    n_sp = len(spades)
    hi_sp = max((c.val for c in spades), default=-1)

    if hi_sp >= RANK_VAL["A"]:
        p *= 0.38
    elif hi_sp == RANK_VAL["K"]:
        p *= 0.60
    elif hi_sp == RANK_VAL["Q"]:
        p *= 0.78
    elif hi_sp == RANK_VAL["J"]:
        p *= 0.88

    if n_sp >= 6:
        p *= 0.45
    elif n_sp == 5:
        p *= 0.65
    elif n_sp == 4:
        p *= 0.82

    # Off-suit high cards: shorter suit = harder to duck
    for s in ("C", "D", "H"):
        off = sorted([c for c in hand if c.suit == s], key=lambda c: -c.val)
        if not off:
            continue
        n = len(off)
        if off[0].rank == "A":
            p *= {1: 0.30, 2: 0.55, 3: 0.75, 4: 0.85}.get(n, 0.90)
        elif off[0].rank == "K":
            # K alone can be forced if opp leads A; K-small usually duckable
            p *= {1: 0.55, 2: 0.82, 3: 0.92}.get(n, 0.96)
        elif off[0].rank == "Q" and n <= 2:
            p *= 0.88

    return max(0.01, min(0.99, p))


def tunable_aggressive_bid(
    hand: list[Card],
    team_score: int,
    opp_score: int,
    partner_bid: Optional[int],
    partner_blind: bool,
    opp_bids: list[int],
    is_first_bidder: bool,
    is_last_bidder: bool,
    params: dict,
) -> tuple[int, bool]:
    """Parameterized bidder; see AGGRESSIVE_DEFAULTS for every knob."""
    P = {**AGGRESSIVE_DEFAULTS, **params}
    aggr = P["aggressiveness"]
    behind = opp_score - team_score
    partner_nilled = partner_bid == 0
    opp_nilled = any(b == 0 for b in opp_bids)

    def chance(p: float) -> bool:
        return random.random() < min(1.0, p * aggr)

    # ----- Blind bidding (last bidder only) -----
    if is_last_bidder:
        committed_total = (partner_bid or 0) + sum(b for b in opp_bids if b > 0)
        tricks_left = max(0, 13 - committed_total)

        def blind_nil_ok() -> bool:
            return partner_bid != 0 and not opp_nilled

        if behind >= 100 and chance(P["blind_prob_b100"]):
            if blind_nil_ok() and chance(P["blind_blind_nil_prob_b100"]):
                return (0, True)
            target = max(4, tricks_left)
            return (min(13 - (partner_bid or 0), target), True)
        if behind >= 50 and chance(P["blind_prob_b50"]):
            target = max(4, tricks_left - 1)
            return (min(13 - (partner_bid or 0), target), True)
        if chance(P["blind_prob_base"]):
            if blind_nil_ok() and chance(P["blind_blind_nil_prob_base"]):
                return (0, True)
            target = max(4, tricks_left - 1)
            return (min(13 - (partner_bid or 0), target), True)

    # ----- Nil decision -----
    nil_allowed = partner_bid != 0 and not opp_nilled
    if nil_allowed:
        if P["nil_mode"] == "ev":
            prob = nil_success_prob(hand)
            if prob >= P["nil_ev_threshold"] and chance(1.0):
                return (0, False)
        else:
            danger = _danger(hand)
            cap = P["nil_danger_cap_behind"] if behind >= P["behind_threshold_nil"] else P["nil_danger_cap"]
            probs = P["nil_probs"]
            if danger <= 1:
                pr = probs[0]
            elif danger <= 2:
                pr = probs[1]
            elif danger <= 3:
                pr = probs[2]
            else:
                pr = probs[3]
            if danger <= cap and chance(pr):
                return (0, False)

    # ----- Normal bid -----
    bid = estimate_tricks(hand)
    noise = P["difficulty_noise"]
    if noise > 0 and random.random() < noise:
        bid = max(1, min(13, bid + random.choice([-2, -1, 1, 2])))

    if (
        partner_bid is not None
        and partner_bid >= P["partner_shade_threshold"]
    ):
        bid = max(1, bid - P["partner_shade_amount"])
    if partner_nilled:
        bid = max(bid, P["partner_nil_floor"])
    if opp_nilled:
        bid = max(1, bid)
    if partner_bid is not None and partner_bid > 0 and bid + partner_bid > 13:
        bid = max(1, 13 - partner_bid)
    return (bid, False)
