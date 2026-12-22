"""Strategy interface + registry for Spades matchups.

A Strategy is a (bid_fn, play_fn) pair with a name. Both are pure functions
of a context dataclass -- no I/O, no randomness except what the strategy
itself chooses to use. Register new strategies with @register("name").
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Callable, Optional

from spades import (
    Card,
    RANK_VAL,
    PARTNER,
    TEAM_OF,
    ai_bid,
    ai_play,
    spades_online_bid,
    estimate_tricks,
    legal_cards,
    _winning_card,
)


@dataclass
class BidContext:
    hand: list[Card]
    player_idx: int
    partner_idx: int
    is_first_bidder: bool
    is_last_bidder: bool
    partner_bid: Optional[int]
    partner_blind: bool
    opp_bids: list[int]
    team_score: int
    opp_score: int
    rules: dict
    team_bags: int = 0
    opp_bags: int = 0


@dataclass
class PlayContext:
    hand: list[Card]
    trick: list[tuple[int, Card]]
    lead_suit: Optional[str]
    spades_broken: bool
    player_idx: int
    partner_idx: int
    bids: list[int]
    blinds: list[bool]
    tricks_won: list[int]
    played_cards: list[Card]
    rules: dict
    # Per-trick history for this hand. Each entry: {"leader": int,
    # "plays": [(pid, Card), ...], "winner": int, "lead_suit": str}.
    # The current (in-progress) trick is NOT included; it's in `trick`.
    past_tricks: list[dict] = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.past_tricks is None:
            self.past_tricks = []

    def voids_by_seat(self) -> dict[int, set[str]]:
        """Inferred voids: a seat that played off-suit to a lead is void of
        that lead suit from then on."""
        out: dict[int, set[str]] = {p: set() for p in range(4)}
        for t in self.past_tricks:
            lead = t["lead_suit"]
            for pid, c in t["plays"][1:]:
                if c.suit != lead:
                    out[pid].add(lead)
        # Also inspect the current in-progress trick.
        if self.lead_suit and self.trick:
            for pid, c in self.trick[1:]:
                if c.suit != self.lead_suit:
                    out[pid].add(self.lead_suit)
        return out


BidFn = Callable[[BidContext], tuple[int, bool]]
PlayFn = Callable[[PlayContext], Card]


@dataclass
class Strategy:
    name: str
    bid: BidFn
    play: PlayFn
    # Optional hooks for stateful strategies. Engine calls these if present.
    on_game_start: Optional[Callable[[list[str]], None]] = None
    on_hand_end: Optional[Callable[[dict], None]] = None


REGISTRY: dict[str, Strategy] = {}


def register(name: str) -> Callable[[tuple[BidFn, PlayFn]], tuple[BidFn, PlayFn]]:
    """Register a (bid_fn, play_fn) tuple under a name."""
    def deco(fns: tuple[BidFn, PlayFn]) -> tuple[BidFn, PlayFn]:
        bid_fn, play_fn = fns
        REGISTRY[name] = Strategy(name=name, bid=bid_fn, play=play_fn)
        return fns
    return deco


def get(name: str) -> Strategy:
    if name not in REGISTRY:
        raise KeyError(f"unknown strategy {name!r}. Known: {sorted(REGISTRY)}")
    return REGISTRY[name]


def list_names() -> list[str]:
    return sorted(REGISTRY)


# -------------------- aggressive (our main strategy) --------------------

def _aggressive_play(ctx: PlayContext) -> Card:
    return ai_play(
        ctx.hand, ctx.trick, ctx.lead_suit, ctx.spades_broken,
        ctx.player_idx, ctx.bids, ctx.tricks_won, ctx.partner_idx,
        difficulty="hard", played_cards=ctx.played_cards,
    )


def make_aggressive(
    aggressiveness: float = 1.0,
    difficulty: str = "hard",
    name: Optional[str] = None,
    **params,
) -> Strategy:
    """Factory for the aggressive strategy.

    aggressiveness: scales nil/blind-nil probabilities.
    difficulty: "easy"/"medium"/"hard" controls noise in play (bid noise via param).
    Other keyword args override any key in tunable.AGGRESSIVE_DEFAULTS, e.g.
    nil_danger_cap=2, nil_mode="ev", nil_ev_threshold=0.65.
    """
    from tunable import tunable_aggressive_bid, AGGRESSIVE_DEFAULTS
    full_params = {**AGGRESSIVE_DEFAULTS, "aggressiveness": aggressiveness, **params}

    def bid_fn(ctx: BidContext) -> tuple[int, bool]:
        return tunable_aggressive_bid(
            ctx.hand, ctx.team_score, ctx.opp_score,
            partner_bid=ctx.partner_bid, partner_blind=ctx.partner_blind,
            opp_bids=ctx.opp_bids,
            is_first_bidder=ctx.is_first_bidder, is_last_bidder=ctx.is_last_bidder,
            params=full_params,
        )

    def play_fn(ctx: PlayContext) -> Card:
        return ai_play(
            ctx.hand, ctx.trick, ctx.lead_suit, ctx.spades_broken,
            ctx.player_idx, ctx.bids, ctx.tricks_won, ctx.partner_idx,
            difficulty=difficulty, played_cards=ctx.played_cards,
        )

    if name is None:
        extras = ",".join(f"{k}={v}" for k, v in params.items())
        name = f"aggressive[a={aggressiveness}" + (f",{extras}" if extras else "") + "]"
    return Strategy(name=name, bid=bid_fn, play=play_fn)


_aggressive_default = make_aggressive(1.0, "hard", name="aggressive")
REGISTRY["aggressive"] = _aggressive_default
_aggressive_bid = _aggressive_default.bid

# EV-gated nil variant
_aggressive_ev = make_aggressive(1.0, "hard", name="aggressive-ev", nil_mode="ev", nil_ev_threshold=0.60)
REGISTRY["aggressive-ev"] = _aggressive_ev

# Conservative (no nil) baseline
_aggressive_safe = make_aggressive(0.0, "hard", name="aggressive-safe")
REGISTRY["aggressive-safe"] = _aggressive_safe


# -------------------- Difficulty + partner presets --------------------

DIFFICULTY_CHOICES = ("easy", "medium", "hard")
PARTNER_STYLE_CHOICES = ("match", "aggressive", "conservative", "ev", "strong")


def resolve_difficulty(difficulty: str) -> Strategy:
    """Opponent strategy for a difficulty level. Backed by round-robin findings."""
    if difficulty == "easy":
        # Over-eager nils, noisy play; bagged often. Should be beatable.
        return make_aggressive(
            aggressiveness=1.5, difficulty="easy",
            nil_danger_cap=5, difficulty_noise=0.35,
            name="opp[easy]",
        )
    if difficulty == "medium":
        # EV-gated nil, moderate aggressiveness, light noise.
        return make_aggressive(
            aggressiveness=0.7, difficulty="medium",
            nil_mode="ev", nil_ev_threshold=0.60,
            difficulty_noise=0.12,
            name="opp[medium]",
        )
    # hard: adaptive-v13 (v7 bid + ai_play + on_game_start/on_hand_end hooks).
    # Same bid/play as v7 so still ~75% vs spades-online, but carries per-game
    # observation state that stays idle against rule-based opponents and is
    # intended for adapting to human patterns.
    return REGISTRY["adaptive-v13"]


def resolve_partner(style: str, difficulty: str) -> Strategy:
    """Partner strategy for a given style. 'match' falls back to difficulty level."""
    if style == "match":
        return resolve_difficulty(difficulty)
    if style == "aggressive":
        return make_aggressive(aggressiveness=1.0, name="partner[aggressive]")
    if style == "conservative":
        return make_aggressive(aggressiveness=0.0, name="partner[conservative]")
    if style == "ev":
        return make_aggressive(
            aggressiveness=1.0, nil_mode="ev", nil_ev_threshold=0.55,
            name="partner[ev]",
        )
    if style == "strong":
        return REGISTRY["adaptive-v13"]
    return resolve_difficulty(difficulty)


def build_seat_strategies(difficulty: str, partner_style: str) -> dict[int, Strategy]:
    """Map AI seats to strategies. Seat 0 = human (not included)."""
    opp = resolve_difficulty(difficulty)
    partner = resolve_partner(partner_style, difficulty)
    return {1: opp, 2: partner, 3: opp}


# Side-effect import to register experimental adaptive strategies.
try:
    import adaptive  # noqa: F401
except Exception:
    pass


# -------------------- spades-online (port) --------------------

def _spades_online_bid(ctx: BidContext) -> tuple[int, bool]:
    return spades_online_bid(
        ctx.hand, ctx.team_score, ctx.opp_score,
        difficulty="hard", partner_bid=ctx.partner_bid,
    )


# No dedicated play fn was exported; reuse ai_play which already implements
# the same high-level principles (nil cover, opp-nil defense, memory).
register("spades-online")((_spades_online_bid, _aggressive_play))


# -------------------- random baseline --------------------

def _random_bid(ctx: BidContext) -> tuple[int, bool]:
    return (random.randint(1, 6), False)


def _random_play(ctx: PlayContext) -> Card:
    return random.choice(legal_cards(ctx.hand, ctx.lead_suit, ctx.spades_broken))


register("random")((_random_bid, _random_play))


# -------------------- basic (deterministic baseline) --------------------
# Bids estimate_tricks exactly; plays lowest legal card unless it can win cheaply.

def _basic_bid(ctx: BidContext) -> tuple[int, bool]:
    bid = max(1, estimate_tricks(ctx.hand))
    if ctx.partner_bid is not None and ctx.partner_bid > 0 and bid + ctx.partner_bid > 13:
        bid = max(1, 13 - ctx.partner_bid)
    return (bid, False)


def _basic_play(ctx: PlayContext) -> Card:
    legal = legal_cards(ctx.hand, ctx.lead_suit, ctx.spades_broken)
    if len(legal) == 1:
        return legal[0]
    # Follow suit: play lowest that beats current winner, else lowest.
    if ctx.lead_suit is not None:
        on_suit = [c for c in legal if c.suit == ctx.lead_suit]
        if on_suit and ctx.trick:
            off = _winning_card(ctx.trick, ctx.lead_suit)
            cur_winner_card = ctx.trick[off][1]
            if cur_winner_card.suit == ctx.lead_suit:
                beats = sorted([c for c in on_suit if c.val > cur_winner_card.val], key=lambda c: c.val)
                if beats:
                    return beats[0]
            return min(on_suit, key=lambda c: c.val)
    # Leading: lowest non-spade, else lowest spade.
    non_spades = [c for c in legal if c.suit != "S"]
    if non_spades:
        return min(non_spades, key=lambda c: c.val)
    return min(legal, key=lambda c: c.val)


register("basic")((_basic_bid, _basic_play))
