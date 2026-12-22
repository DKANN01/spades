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


@dataclass
class GameResult:
    hands: list[HandResult] = field(default_factory=list)
    team_scores: list[int] = field(default_factory=lambda: [0, 0])
    team_bags: list[int] = field(default_factory=lambda: [0, 0])
    winner: int = -1  # 0 or 1

    @property
    def n_hands(self) -> int:
        return len(self.hands)


def play_hand(
    strategies: list[Strategy],
    dealer: int,
    team_scores: list[int],
    team_bags: list[int],
    rules: dict,
) -> HandResult:
    deck = new_deck()
    random.shuffle(deck)
    hands = [sort_hand(deck[i * 13:(i + 1) * 13]) for i in range(4)]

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
        )
        bid, blind = strategies[pid].bid(ctx)
        bids[pid] = bid
        blinds[pid] = blind
        has_bid.add(pid)

    tricks_won = [0] * 4
    leader = first
    spades_broken = False
    played_cards: list[Card] = []
    for _t in range(13):
        trick: list[tuple[int, Card]] = []
        lead_suit: Optional[str] = None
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
    )


def play_game(
    strategies: list[Strategy],
    rules: Optional[dict] = None,
    seed: Optional[int] = None,
    max_hands: int = 200,
) -> GameResult:
    if rules is None:
        rules = DEFAULT_SETTINGS["rules"]
    if seed is not None:
        random.seed(seed)
    result = GameResult()
    dealer = random.randint(0, 3)
    target = rules["target_score"]
    while True:
        hr = play_hand(strategies, dealer, result.team_scores, result.team_bags, rules)
        result.hands.append(hr)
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
