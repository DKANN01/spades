"""Smart play engine that uses PlayContext.past_tricks.

Improvements over ai_play:
  - Void inference from the full per-trick history (via ctx.voids_by_seat()).
  - When leading, prefer suits where the next opponent still has cards and
    can't trump cheaply.
  - When leading with an opp-nil active, lead a suit they still hold and a
    HIGH card there, to force them to win.
  - When covering partner-nil, play minimum-beating on-suit when possible
    (kept from ai_play), else dump the highest safe card.
  - Falls back to ai_play's logic for tricky branches (own nil, mid-trick
    follow, etc.) rather than re-deriving everything.

The dominant win should come from two places vs old ai_play:
  (a) Not leading into a void (opp otherwise ruffs for free).
  (b) Actively breaking opp nil by leading into a suit we KNOW they hold.
"""
from __future__ import annotations

from typing import Optional

from spades import (
    Card,
    RANK_VAL,
    PARTNER,
    legal_cards,
    _winning_card,
    ai_play,
    can_win_suit,
)
from strategies import PlayContext


def _cards_seen_by_suit(played: list[Card], my_hand: list[Card]) -> dict[str, int]:
    seen = {"C": 0, "D": 0, "H": 0, "S": 0}
    for c in played:
        seen[c.suit] += 1
    for c in my_hand:
        seen[c.suit] += 1
    return seen


def _opp_known_holds_suit(voids: dict[int, set[str]], seen_by_suit: dict[str, int],
                          opp: int, suit: str) -> bool:
    """True if we can be sure opponent `opp` still has at least one card of `suit`.
    Conservative: returns True only when the opp has NOT shown a void AND some
    cards of that suit are still unaccounted for."""
    if suit in voids[opp]:
        return False
    # If 13 of the suit are already accounted for (my hand + played), nobody has any.
    return seen_by_suit[suit] < 13


def smart_play(ctx: PlayContext) -> Card:
    legal = legal_cards(ctx.hand, ctx.lead_suit, ctx.spades_broken)
    if len(legal) == 1:
        return legal[0]

    voids = ctx.voids_by_seat()
    seen = _cards_seen_by_suit(ctx.played_cards, ctx.hand)

    my_bid = ctx.bids[ctx.player_idx]
    partner_bid = ctx.bids[ctx.partner_idx]
    opps = [p for p in range(4) if p != ctx.player_idx and p != ctx.partner_idx]
    active_nil_opps = [p for p in opps if ctx.bids[p] == 0 and ctx.tricks_won[p] == 0]
    partner_active_nil = partner_bid == 0 and ctx.tricks_won[ctx.partner_idx] == 0

    def lowest(cards: list[Card]) -> Card:
        return min(cards, key=lambda c: (c.val, 1 if c.suit == "S" else 0))

    def highest(cards: list[Card]) -> Card:
        return max(cards, key=lambda c: c.val)

    # ===== Leading =====
    if ctx.lead_suit is None:
        return _lead_decision(
            ctx, legal, voids, seen, active_nil_opps, partner_active_nil,
            lowest, highest,
        )

    # ===== Following =====
    # Delegate mid-trick decisions to the existing ai_play; it has the
    # correct branches for own-nil, partner-nil cover, opp-nil defense,
    # and save-the-king. Our edge is in LEADING.
    return ai_play(
        ctx.hand, ctx.trick, ctx.lead_suit, ctx.spades_broken,
        ctx.player_idx, ctx.bids, ctx.tricks_won, ctx.partner_idx,
        difficulty="hard", played_cards=ctx.played_cards,
    )


def _lead_decision(ctx: PlayContext, legal: list[Card], voids: dict[int, set[str]],
                   seen: dict[str, int], active_nil_opps: list[int],
                   partner_active_nil: bool, lowest, highest) -> Card:
    """Choose a card to lead using void + opp-nil information."""

    # Attack active opp-nil: lead highest in a suit the nil opp is known to
    # hold. Prefer low enough to not waste a key card -- A or K in a suit
    # where opp has a short holding is ideal.
    if active_nil_opps:
        nil_opp = active_nil_opps[0]
        # Suit priority: opp known to hold, AND we have a card that beats
        # anything they might duck with (A or K).
        for suit in ("C", "D", "H"):  # non-spades first
            if suit in voids[nil_opp]:
                continue
            if seen[suit] >= 13:
                continue
            my_in_suit = sorted([c for c in legal if c.suit == suit], key=lambda c: -c.val)
            if not my_in_suit:
                continue
            top = my_in_suit[0]
            if top.val >= RANK_VAL["K"]:
                return top
        # Fallback: lead highest non-spade.
        non_spades = [c for c in legal if c.suit != "S"]
        if non_spades:
            return highest(non_spades)

    # My team's priority: take tricks we're owed.
    non_spades = [c for c in legal if c.suit != "S"]

    # Lead a guaranteed winner if we have one, preferring a suit where the
    # NEXT seat (left) isn't void -- so they can't trump cheaply.
    next_opp = (ctx.player_idx + 1) % 4
    guaranteed = [
        c for c in legal
        if c.suit != "S" and can_win_suit(c, ctx.hand, ctx.played_cards)
    ]
    if guaranteed:
        safe = [c for c in guaranteed if c.suit not in voids[next_opp]]
        pool = safe or guaranteed
        # Lead the LOWEST guaranteed winner (saves our high ones).
        return min(pool, key=lambda c: c.val)

    # If partner nilled, we want to take tricks. Lead highest non-spade.
    if partner_active_nil and non_spades:
        return highest(non_spades)

    # Default: lead low from a long non-spade suit, preferring a suit the
    # next opp isn't void in. Avoids throwing tricks to a cheap trump.
    if non_spades:
        suit_lens: dict[str, int] = {}
        for c in non_spades:
            suit_lens[c.suit] = suit_lens.get(c.suit, 0) + 1
        # Avoid suits the next opp is void in (they'd trump).
        preferred_suits = sorted(
            suit_lens.keys(),
            key=lambda s: (s in voids[next_opp], -suit_lens[s]),
        )
        for s in preferred_suits:
            pool = [c for c in non_spades if c.suit == s]
            return min(pool, key=lambda c: c.val)

    # Only spades left (or spades-broken fallback).
    return lowest(legal)
