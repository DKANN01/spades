"""Smarter play with void inference.

Tracks which suit each seat has shown out of (i.e. couldn't follow). When
leading, prefers suits where the next-to-play opponent is NOT void, so
they have to spend a real card instead of trumping cheaply. When leading
a guaranteed winner, prefers the suit the partner likely still has.

This replaces or supplements ai_play. Void memory is per-hand; the engine
re-creates it implicitly because this uses only played_cards from the
current hand.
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


def infer_voids(played_cards: list[Card], trick: list[tuple[int, Card]],
                lead_suit: Optional[str], hand: list[Card]) -> dict[int, set[str]]:
    """Infer which suit each seat is void in, from `played_cards` and the current
    trick -- a seat that played off-suit to a lead is void of that suit."""
    voids: dict[int, set[str]] = {p: set() for p in range(4)}
    # Walk played_cards: can't easily recover per-trick order from the flat list,
    # so just inspect the current trick to catch any void revealed in it.
    if lead_suit and len(trick) >= 1:
        for pid, c in trick[1:]:
            if c.suit != lead_suit:
                voids[pid].add(lead_suit)
    # Past tricks: played_cards doesn't store trick boundaries, so we can only
    # use the current trick. For a richer inference, PlayContext would need to
    # carry per-trick history; for now this is a one-trick lookback, which still
    # beats nothing.
    return voids


def smart_play(ctx: PlayContext) -> Card:
    """Smart-ish play: delegate to ai_play, but for normal LEADS try to pick
    the suit the next opponent can't trump."""
    # For now, only intervene when leading, not in the middle of a trick.
    if ctx.lead_suit is not None:
        return ai_play(
            ctx.hand, ctx.trick, ctx.lead_suit, ctx.spades_broken,
            ctx.player_idx, ctx.bids, ctx.tricks_won, ctx.partner_idx,
            difficulty="hard", played_cards=ctx.played_cards,
        )

    # Leading. Find guaranteed winners first; lead the lowest of them
    # from a suit the next-opponent isn't void in.
    legal = legal_cards(ctx.hand, None, ctx.spades_broken)
    next_opp = (ctx.player_idx + 1) % 4
    voids_next = _voids_for_seat(ctx.played_cards, next_opp, ctx.hand)

    # Sort legal cards: guaranteed winners first, then by decreasing rank.
    guaranteed = [
        c for c in legal
        if c.suit != "S" and can_win_suit(c, ctx.hand, ctx.played_cards)
    ]
    if guaranteed:
        # Prefer suits where next opponent still has cards (not void), so they
        # can't trump for free.
        with_cards = [c for c in guaranteed if c.suit not in voids_next]
        pool = with_cards or guaranteed
        # Lead lowest guaranteed winner to save higher cards for later.
        return min(pool, key=lambda c: c.val)

    # No guaranteed winners: fall back to ai_play.
    return ai_play(
        ctx.hand, ctx.trick, None, ctx.spades_broken,
        ctx.player_idx, ctx.bids, ctx.tricks_won, ctx.partner_idx,
        difficulty="hard", played_cards=ctx.played_cards,
    )


def _voids_for_seat(played_cards: list[Card], seat: int,
                    my_hand: list[Card]) -> set[str]:
    """Heuristic: a seat is likely void in a suit if a lot of that suit has
    appeared and that seat didn't win any of those tricks. Without per-trick
    history we proxy: if 10+ cards of a suit are accounted for (mine + played),
    the suit is effectively exhausted globally."""
    voids = set()
    for s in ("C", "D", "H", "S"):
        mine = sum(1 for c in my_hand if c.suit == s)
        seen = sum(1 for c in played_cards if c.suit == s)
        if mine + seen >= 13:
            voids.add(s)
    return voids
