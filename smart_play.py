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

make_smart_play(fix_guaranteed=False, fix_partner_nil=False) returns a
callable; the default is the original behaviour, and each flag enables
one surgical fix from the classifier diagnosis.
"""
from __future__ import annotations

from typing import Callable, Optional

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
    """True if we can be sure opponent `opp` still has at least one card of `suit`."""
    if suit in voids[opp]:
        return False
    return seen_by_suit[suit] < 13


def _void_guarded_winner(card: Card, ctx: PlayContext,
                         voids: dict[int, set[str]]) -> bool:
    """True iff `card` is a non-spade AND:
      - it's a `can_win_suit` winner by rank (no higher rank outstanding), AND
      - neither opponent is void in that suit (so nobody can trump it).
    Fix #1: the original smart_play trusted `can_win_suit` alone, which is
    why 47% of "guaranteed" leads got ruffed."""
    if card.suit == "S":
        return False
    if not can_win_suit(card, ctx.hand, ctx.played_cards):
        return False
    opps = [p for p in range(4)
            if p != ctx.player_idx and p != ctx.partner_idx]
    for opp in opps:
        if card.suit in voids[opp]:
            return False
    return True


def make_smart_play(fix_guaranteed: bool = False,
                    fix_partner_nil: bool = False) -> Callable[[PlayContext], Card]:
    """Factory for smart_play variants. See module docstring for flags."""

    def _play(ctx: PlayContext) -> Card:
        legal = legal_cards(ctx.hand, ctx.lead_suit, ctx.spades_broken)
        if len(legal) == 1:
            return legal[0]

        voids = ctx.voids_by_seat()
        seen = _cards_seen_by_suit(ctx.played_cards, ctx.hand)

        partner_bid = ctx.bids[ctx.partner_idx]
        opps = [p for p in range(4)
                if p != ctx.player_idx and p != ctx.partner_idx]
        active_nil_opps = [p for p in opps
                           if ctx.bids[p] == 0 and ctx.tricks_won[p] == 0]
        partner_active_nil = (partner_bid == 0
                              and ctx.tricks_won[ctx.partner_idx] == 0)

        def lowest(cards: list[Card]) -> Card:
            return min(cards, key=lambda c: (c.val, 1 if c.suit == "S" else 0))

        def highest(cards: list[Card]) -> Card:
            return max(cards, key=lambda c: c.val)

        if ctx.lead_suit is None:
            return _lead_decision(
                ctx, legal, voids, seen, active_nil_opps, partner_active_nil,
                lowest, highest,
                fix_guaranteed=fix_guaranteed, fix_partner_nil=fix_partner_nil,
            )

        return ai_play(
            ctx.hand, ctx.trick, ctx.lead_suit, ctx.spades_broken,
            ctx.player_idx, ctx.bids, ctx.tricks_won, ctx.partner_idx,
            difficulty="hard", played_cards=ctx.played_cards,
        )

    return _play


# Default (original) smart_play — kept so existing registrations keep working.
smart_play = make_smart_play(fix_guaranteed=False, fix_partner_nil=False)


def _lead_decision(ctx: PlayContext, legal: list[Card], voids: dict[int, set[str]],
                   seen: dict[str, int], active_nil_opps: list[int],
                   partner_active_nil: bool, lowest, highest,
                   fix_guaranteed: bool = False,
                   fix_partner_nil: bool = False) -> Card:
    """Choose a card to lead using void + opp-nil information.

    Fix flags:
      fix_guaranteed   -- use void-guarded winner test (both opps must hold suit).
      fix_partner_nil  -- when partner nilled, only lead high if truly guaranteed;
                          else lead low from the longest non-spade suit.
    """

    # Attack active opp-nil: lead highest in a suit the nil opp is known to hold.
    if active_nil_opps:
        nil_opp = active_nil_opps[0]
        for suit in ("C", "D", "H"):
            if suit in voids[nil_opp]:
                continue
            if seen[suit] >= 13:
                continue
            my_in_suit = sorted([c for c in legal if c.suit == suit],
                                key=lambda c: -c.val)
            if not my_in_suit:
                continue
            top = my_in_suit[0]
            if top.val >= RANK_VAL["K"]:
                return top
        non_spades = [c for c in legal if c.suit != "S"]
        if non_spades:
            return highest(non_spades)

    non_spades = [c for c in legal if c.suit != "S"]

    # "Guaranteed winner" leading.
    next_opp = (ctx.player_idx + 1) % 4
    if fix_guaranteed:
        guaranteed = [c for c in legal if _void_guarded_winner(c, ctx, voids)]
    else:
        guaranteed = [c for c in legal
                      if c.suit != "S"
                      and can_win_suit(c, ctx.hand, ctx.played_cards)]
    if guaranteed:
        safe = [c for c in guaranteed if c.suit not in voids[next_opp]]
        pool = safe or guaranteed
        return min(pool, key=lambda c: c.val)

    # Partner nil cover.
    if partner_active_nil and non_spades:
        if fix_partner_nil:
            # Only lead high if we have a void-guarded top; otherwise lead
            # low from the longest non-spade (take tricks via length).
            top_candidates = [c for c in non_spades
                              if _void_guarded_winner(c, ctx, voids)]
            if top_candidates:
                return max(top_candidates, key=lambda c: c.val)
            suit_lens: dict[str, int] = {}
            for c in non_spades:
                suit_lens[c.suit] = suit_lens.get(c.suit, 0) + 1
            best_suit = max(suit_lens.keys(), key=lambda s: suit_lens[s])
            pool = [c for c in non_spades if c.suit == best_suit]
            return min(pool, key=lambda c: c.val)
        return highest(non_spades)

    # Default low lead.
    if non_spades:
        suit_lens = {}
        for c in non_spades:
            suit_lens[c.suit] = suit_lens.get(c.suit, 0) + 1
        preferred_suits = sorted(
            suit_lens.keys(),
            key=lambda s: (s in voids[next_opp], -suit_lens[s]),
        )
        for s in preferred_suits:
            pool = [c for c in non_spades if c.suit == s]
            return min(pool, key=lambda c: c.val)

    return lowest(legal)
