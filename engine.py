"""Headless Spades engine for strategy matchups.

No printing, no input. One Strategy per seat (0..3). Teams are {0,2} and {1,3}.
play_game runs full games (to target_score); play_hand runs a single hand.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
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
    score_hand,
)
from strategies import Strategy, BidContext, PlayContext


@dataclass
class HandResult:
    bids: list[int]
    blinds: list[bool]
    tricks_won: list[int]
    team_delta: list[int]
    team_bags_after: list[int]
    # Populated only when trace=True
    dealer: int = -1
    starting_hands: Optional[list[list[str]]] = None  # per seat, list of "AS" strings
    tricks: Optional[list[dict]] = None  # [{"leader": int, "plays": [[pid, "AS"], ...], "winner": int}]


@dataclass
class GameResult:
    hands: list[HandResult] = field(default_factory=list)
    team_scores: list[int] = field(default_factory=lambda: [0, 0])
    team_bags: list[int] = field(default_factory=lambda: [0, 0])
    winner: int = -1  # 0 or 1
    strategy_names: list[str] = field(default_factory=list)  # per seat 0..3

    @property
    def n_hands(self) -> int:
        return len(self.hands)


def play_hand(
    strategies: list[Strategy],
    dealer: int,
    team_scores: list[int],
    team_bags: list[int],
    rules: dict,
    trace: bool = False,
) -> HandResult:
    deck = new_deck()
    random.shuffle(deck)
    hands = [sort_hand(deck[i * 13:(i + 1) * 13]) for i in range(4)]
    starting_hands = [[str(c) for c in h] for h in hands] if trace else None
    trick_trace: list[dict] = [] if trace else None  # type: ignore[assignment]

    bids = [0] * 4
    blinds = [False] * 4
    has_bid: set[int] = set()
    first = (dealer + 1) % 4
    for i in range(4):
        pid = (first + i) % 4
        partner_p = PARTNER[pid]
        opp_ps = [p for p in range(4) if p != pid and p != partner_p]
        ctx = BidContext(
            hand=hands[pid],
            player_idx=pid,
            partner_idx=partner_p,
            is_first_bidder=(i == 0),
            is_last_bidder=(i == 3),
            partner_bid=bids[partner_p] if partner_p in has_bid else None,
            partner_blind=blinds[partner_p] if partner_p in has_bid else False,
            opp_bids=[bids[p] for p in opp_ps if p in has_bid],
            team_score=team_scores[TEAM_OF[pid]],
            opp_score=team_scores[1 - TEAM_OF[pid]],
            rules=rules,
            team_bags=team_bags[TEAM_OF[pid]],
            opp_bags=team_bags[1 - TEAM_OF[pid]],
        )
        bid, blind = strategies[pid].bid(ctx)
        bids[pid] = bid
        blinds[pid] = blind
        has_bid.add(pid)

    tricks_won = [0] * 4
    leader = first
    spades_broken = False
    played_cards: list[Card] = []
    past_tricks: list[dict] = []
    for _t in range(13):
        trick: list[tuple[int, Card]] = []
        lead_suit: Optional[str] = None
        trick_leader = leader
        for i in range(4):
            pid = (leader + i) % 4
            ctx = PlayContext(
                hand=hands[pid],
                trick=trick,
                lead_suit=lead_suit,
                spades_broken=spades_broken,
                player_idx=pid,
                partner_idx=PARTNER[pid],
                bids=bids,
                blinds=blinds,
                tricks_won=tricks_won,
                played_cards=played_cards,
                rules=rules,
                past_tricks=past_tricks,
            )
            card = strategies[pid].play(ctx)
            legal = legal_cards(hands[pid], lead_suit, spades_broken)
            if card not in legal:
                # Guard against buggy strategies: fall back to any legal card.
                card = legal[0]
            hands[pid].remove(card)
            trick.append((pid, card))
            if lead_suit is None:
                lead_suit = card.suit
            if card.suit == "S":
                spades_broken = True
        winner = trick[_winning_card(trick, lead_suit)][0]  # type: ignore[arg-type]
        for _, c in trick:
            played_cards.append(c)
        past_tricks.append({
            "leader": trick_leader,
            "lead_suit": lead_suit,
            "plays": list(trick),
            "winner": winner,
        })
        if trace:
            trick_trace.append({  # type: ignore[union-attr]
                "leader": leader,
                "plays": [[pid, str(c)] for pid, c in trick],
                "winner": winner,
            })
        tricks_won[winner] += 1
        leader = winner

    delta, new_bags, _summary = score_hand(bids, blinds, tricks_won, team_bags, rules)
    team_scores[0] += delta[0]
    team_scores[1] += delta[1]
    team_bags[0] = new_bags[0]
    team_bags[1] = new_bags[1]

    return HandResult(
        bids=bids,
        blinds=blinds,
        tricks_won=tricks_won,
        team_delta=delta,
        team_bags_after=list(team_bags),
        dealer=dealer,
        starting_hands=starting_hands,
        tricks=trick_trace,
    )


def play_game(
    strategies: list[Strategy],
    rules: Optional[dict] = None,
    seed: Optional[int] = None,
    max_hands: int = 200,
    trace: bool = False,
) -> GameResult:
    if rules is None:
        rules = DEFAULT_SETTINGS["rules"]
    if seed is not None:
        random.seed(seed)
    result = GameResult(strategy_names=[s.name for s in strategies])
    seat_names = [s.name for s in strategies]
    for s in strategies:
        if s.on_game_start is not None:
            s.on_game_start(seat_names)
    dealer = random.randint(0, 3)
    target = rules["target_score"]
    while True:
        hr = play_hand(strategies, dealer, result.team_scores, result.team_bags, rules, trace=trace)
        result.hands.append(hr)
        hr_dict = {
            "bids": hr.bids, "blinds": hr.blinds, "tricks_won": hr.tricks_won,
            "team_delta": hr.team_delta, "team_bags_after": hr.team_bags_after,
            "team_scores": list(result.team_scores),
        }
        for s in strategies:
            if s.on_hand_end is not None:
                s.on_hand_end(hr_dict)
        dealer = (dealer + 1) % 4
        s0, s1 = result.team_scores
        if max(s0, s1) >= target and s0 != s1:
            break
        if len(result.hands) >= max_hands:
            break
    if result.team_scores[0] > result.team_scores[1]:
        result.winner = 0
    elif result.team_scores[1] > result.team_scores[0]:
        result.winner = 1
    return result


def game_to_dict(gr: GameResult) -> dict:
    """Serialize a GameResult (with traces) to a plain dict for JSON."""
    return {
        "strategy_names": gr.strategy_names,
        "team_scores": gr.team_scores,
        "team_bags": gr.team_bags,
        "winner": gr.winner,
        "hands": [
            {
                "dealer": h.dealer,
                "bids": h.bids,
                "blinds": h.blinds,
                "tricks_won": h.tricks_won,
                "team_delta": h.team_delta,
                "team_bags_after": h.team_bags_after,
                "starting_hands": h.starting_hands,
                "tricks": h.tricks,
            }
            for h in gr.hands
        ],
    }
