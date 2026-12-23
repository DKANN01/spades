"""Stepwise web-friendly Spades game state.

Reuses the headless engine primitives (BidContext, PlayContext, legal_cards,
score_hand, strategies) but drives the hand forward in steps so the browser
can pause for human input.

phase transitions:
    deal -> bid  -> play -> hand_end -> (deal | game_end)
"""
from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field
from typing import Optional

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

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
from strategies import (
    Strategy,
    BidContext,
    PlayContext,
    build_seat_strategies,
)


PLAYER_NAMES = ["You", "West", "Partner", "East"]


def card_to_str(c: Card) -> str:
    return f"{c.rank}{c.suit}"


def str_to_card(s: str) -> Card:
    return Card(rank=s[:-1], suit=s[-1])


@dataclass
class HandLogEntry:
    kind: str                       # "bid" | "play" | "trick_end" | "hand_end"
    seat: Optional[int] = None
    card: Optional[str] = None
    bid: Optional[int] = None
    blind: Optional[bool] = None
    winner: Optional[int] = None
    tricks_won: Optional[list[int]] = None
    team_delta: Optional[list[int]] = None
    team_scores: Optional[list[int]] = None
    team_bags: Optional[list[int]] = None


class WebGame:
    """One Spades game, driven step-by-step from the server."""

    def __init__(self, difficulty: str = "hard", partner_style: str = "match",
                 seed: Optional[int] = None,
                 human_seats: Optional[set[int]] = None):
        """human_seats: which seats are driven by a human client; the rest
        are driven by AI. Default {0} keeps single-player behavior."""
        self.game_id = uuid.uuid4().hex[:12]
        self.rules = dict(DEFAULT_SETTINGS["rules"])
        self.difficulty = difficulty
        self.partner_style = partner_style
        self.human_seats: set[int] = set(human_seats) if human_seats is not None else {0}
        if seed is not None:
            random.seed(seed)
        self.strategies_map: dict[int, Strategy] = build_seat_strategies(
            difficulty, partner_style
        )
        # Human seats get no strategy; AI seats take the slot-appropriate one.
        self.seat_strategies: list[Optional[Strategy]] = []
        for seat in range(4):
            if seat in self.human_seats:
                self.seat_strategies.append(None)
            else:
                # Seat 2 is the human-perspective partner slot; other seats
                # are opponents. build_seat_strategies already provides the
                # right strategy per slot.
                self.seat_strategies.append(self.strategies_map.get(seat))
        seat_names = [
            "You" if self.seat_strategies[i] is None else self.seat_strategies[i].name
            for i in range(4)
        ]
        for s in self.seat_strategies[1:]:
            if s and s.on_game_start is not None:
                s.on_game_start(seat_names)

        self.team_scores: list[int] = [0, 0]
        self.team_bags: list[int] = [0, 0]
        self.dealer = random.randint(0, 3)
        self.phase = "deal"
        self.hands_played = 0
        # Per-player per-hand records: [seat0, seat1, seat2, seat3].
        self.player_hands: list[list[dict]] = [[], [], [], []]
        self.rounds: list[dict] = []   # per-hand summary for the UI round log

        # Per-hand state (reset by _new_hand)
        self.hand_log: list[HandLogEntry] = []
        self.hands: list[list[Card]] = [[] for _ in range(4)]
        self.bids: list[int] = [0] * 4
        self.blinds: list[bool] = [False] * 4
        self.has_bid: set[int] = set()
        self.bid_order: list[int] = []
        self.bid_idx = 0
        self.tricks_won = [0, 0, 0, 0]
        self.trick: list[tuple[int, Card]] = []
        self.lead_suit: Optional[str] = None
        self.spades_broken = False
        self.played_cards: list[Card] = []
        self.past_tricks: list[dict] = []
        self.leader = 0
        self.trick_idx = 0
        self.next_to_act: Optional[int] = None
        self.last_trick_winner: Optional[int] = None  # for UI "last trick taken by"

        self._new_hand()
        self._advance()

    # ---------- Public API ----------

    def apply_bid(self, seat: int, bid: int, blind: bool) -> None:
        if self.phase != "bid":
            raise ValueError(f"not in bid phase (phase={self.phase})")
        if seat not in self.human_seats:
            raise ValueError("seat is not controlled by a human")
        if self.next_to_act != seat:
            raise ValueError("not your turn to bid")
        self._record_bid(seat, bid, blind)
        self.bid_idx += 1
        self._advance()

    def apply_play(self, seat: int, card_str: str) -> None:
        if self.phase != "play":
            raise ValueError(f"not in play phase (phase={self.phase})")
        if seat not in self.human_seats:
            raise ValueError("seat is not controlled by a human")
        if self.next_to_act != seat:
            raise ValueError("not your turn to play")
        card = str_to_card(card_str)
        legal = legal_cards(self.hands[seat], self.lead_suit, self.spades_broken)
        if card not in legal:
            raise ValueError(f"illegal card: {card_str}")
        self._play_card(seat, card)
        self._advance()

    def next_trick(self) -> None:
        """Finalize the just-completed trick. Any human may trigger; the
        call is idempotent so multiple clients can advance safely."""
        if self.phase != "trick_complete":
            return
        self._finish_trick()
        if self.trick_idx >= 13:
            self._finish_hand()
            return
        self.phase = "play"
        self._advance()

    def next_hand(self) -> None:
        """Advance to the next hand (or game_end). Idempotent."""
        if self.phase != "hand_end":
            return
        target = self.rules["target_score"]
        if max(self.team_scores) >= target and self.team_scores[0] != self.team_scores[1]:
            self.phase = "game_end"
            return
        self.dealer = (self.dealer + 1) % 4
        self._new_hand()
        self._advance()

    def to_dict(self, seat: int = 0, player_names: Optional[list[str]] = None) -> dict:
        """Return a view of the game state from `seat`'s perspective.
        Only that seat's cards are included; every other hand stays hidden."""
        names = player_names if player_names is not None else PLAYER_NAMES
        return {
            "game_id": self.game_id,
            "phase": self.phase,
            "team_scores": self.team_scores,
            "team_bags": self.team_bags,
            "dealer": self.dealer,
            "player_names": names,
            "your_seat": seat,
            "human_seats": sorted(self.human_seats),
            "difficulty": self.difficulty,
            "partner_style": self.partner_style,
            "your_hand": [card_to_str(c) for c in self.hands[seat]],
            "your_legal": [
                card_to_str(c)
                for c in legal_cards(self.hands[seat], self.lead_suit, self.spades_broken)
            ] if self.phase == "play" and self.next_to_act == seat else [],
            "bids": self.bids,
            "blinds": self.blinds,
            "has_bid": sorted(self.has_bid),
            "bid_order": self.bid_order,
            "tricks_won": self.tricks_won,
            "trick": [(pid, card_to_str(c)) for pid, c in self.trick],
            "lead_suit": self.lead_suit,
            "spades_broken": self.spades_broken,
            "leader": self.leader,
            "trick_idx": self.trick_idx,
            "next_to_act": self.next_to_act,
            "last_trick_winner": self.last_trick_winner,
            "hand_log": [entry.__dict__ for entry in self.hand_log],
            "hands_played": self.hands_played,
            "rounds": self.rounds,
            "human_stats": self._human_stats(),
            "game_stats": self._all_player_stats(),
            "game_over_pending": (
                self.phase == "hand_end"
                and max(self.team_scores) >= self.rules["target_score"]
                and self.team_scores[0] != self.team_scores[1]
            ),
            "winner_team": (
                0 if self.team_scores[0] > self.team_scores[1]
                else 1 if self.team_scores[1] > self.team_scores[0]
                else None
            ) if self.phase == "game_end" else None,
        }

    # ---------- Internals ----------

    @staticmethod
    def _stats_for(records: list[dict]) -> dict:
        n = len(records)
        if n == 0:
            return {"hands": 0}
        over = sum(1 for h in records if h["bid"] > 0 and h["tricks"] > h["bid"])
        under = sum(1 for h in records if h["bid"] > 0 and h["tricks"] < h["bid"])
        exact = sum(1 for h in records if h["bid"] > 0 and h["tricks"] == h["bid"])
        nil_bids = [h for h in records if h["bid"] == 0]
        nil_made = sum(1 for h in nil_bids if h["tricks"] == 0)
        blind_bids = [h for h in records if h["blind"]]
        # Blind bids are an individual contract: nil blind = 0 tricks, else
        # the bidder must personally take at least their blind bid.
        blind_made = sum(1 for h in blind_bids if (
            h["tricks"] == 0 if h["bid"] == 0 else h["tricks"] >= h["bid"]
        ))

        def pct(num: int, denom: int) -> Optional[float]:
            return round(100 * num / denom, 1) if denom else None

        avg_bid = round(sum(h["bid"] for h in records) / n, 2)
        avg_bags = round(sum(h.get("team_bags_earned", 0) for h in records) / n, 2)

        return {
            "hands": n,
            "avg_bid": avg_bid,
            "avg_bags": avg_bags,
            "bid_over_pct": pct(over, n),
            "bid_under_pct": pct(under, n),
            "bid_exact_pct": pct(exact, n),
            "nil_bids": len(nil_bids),
            "nil_rate_pct": pct(len(nil_bids), n),
            "nil_success_pct": pct(nil_made, len(nil_bids)),
            "blind_bids": len(blind_bids),
            "blind_rate_pct": pct(len(blind_bids), n),
            "blind_success_pct": pct(blind_made, len(blind_bids)),
        }

    def _human_stats(self) -> dict:
        return self._stats_for(self.player_hands[0])

    def _all_player_stats(self) -> dict:
        # Aggregate across every seat (you + partner + both opponents).
        combined: list[dict] = []
        for lst in self.player_hands:
            combined.extend(lst)
        return self._stats_for(combined)

    def _new_hand(self) -> None:
        deck = new_deck()
        random.shuffle(deck)
        self.hands = [sort_hand(deck[i * 13:(i + 1) * 13]) for i in range(4)]
        self.bids = [0] * 4
        self.blinds = [False] * 4
        self.has_bid = set()
        first = (self.dealer + 1) % 4
        self.bid_order = [(first + i) % 4 for i in range(4)]
        self.bid_idx = 0
        self.tricks_won = [0, 0, 0, 0]
        self.trick = []
        self.lead_suit = None
        self.spades_broken = False
        self.played_cards = []
        self.past_tricks = []
        self.leader = first
        self.trick_idx = 0
        self.hand_log = []
        self.last_trick_winner = None
        self.phase = "bid"
        self.next_to_act = self.bid_order[0]

    def _advance(self) -> None:
        """Drive the game forward until it's human's turn or hand ends."""
        while True:
            if self.phase == "bid":
                if self.bid_idx >= 4:
                    self.phase = "play"
                    self.next_to_act = self.leader
                    continue
                pid = self.bid_order[self.bid_idx]
                if pid in self.human_seats:
                    self.next_to_act = pid
                    return
                self._ai_bid(pid)
                self.bid_idx += 1
                continue

            if self.phase == "play":
                if len(self.trick) == 4:
                    # Precompute the winner for the UI banner.
                    self.last_trick_winner = self.trick[
                        _winning_card(self.trick, self.lead_suit)
                    ][0]
                    # Last trick of the hand: skip the "Next trick" pause
                    # and go straight to hand_end so the client shows the
                    # round score + "Next hand" button in one step.
                    if self.trick_idx + 1 >= 13:
                        self._finish_trick()
                        self._finish_hand()
                        return
                    self.phase = "trick_complete"
                    self.next_to_act = None
                    return
                pid = (self.leader + len(self.trick)) % 4
                if pid in self.human_seats:
                    self.next_to_act = pid
                    return
                self._ai_play(pid)
                continue

            # hand_end or game_end — stop
            return

    def _ai_bid(self, pid: int) -> None:
        i = self.bid_idx
        partner_p = PARTNER[pid]
        opp_ps = [p for p in range(4) if p != pid and p != partner_p]
        pbid = self.bids[partner_p] if partner_p in self.has_bid else None
        pblind = self.blinds[partner_p] if partner_p in self.has_bid else False
        o_bids = [self.bids[p] for p in opp_ps if p in self.has_bid]
        ctx = BidContext(
            hand=self.hands[pid], player_idx=pid, partner_idx=partner_p,
            is_first_bidder=(i == 0), is_last_bidder=(i == 3),
            partner_bid=pbid, partner_blind=pblind, opp_bids=o_bids,
            team_score=self.team_scores[TEAM_OF[pid]],
            opp_score=self.team_scores[1 - TEAM_OF[pid]],
            rules=self.rules,
            team_bags=self.team_bags[TEAM_OF[pid]],
            opp_bags=self.team_bags[1 - TEAM_OF[pid]],
        )
        bid, blind = self.seat_strategies[pid].bid(ctx)
        self._record_bid(pid, bid, blind)

    def _record_bid(self, pid: int, bid: int, blind: bool) -> None:
        self.bids[pid] = bid
        self.blinds[pid] = blind
        self.has_bid.add(pid)
        self.hand_log.append(HandLogEntry(kind="bid", seat=pid, bid=bid, blind=blind))

    def _ai_play(self, pid: int) -> None:
        ctx = PlayContext(
            hand=self.hands[pid], trick=self.trick, lead_suit=self.lead_suit,
            spades_broken=self.spades_broken,
            player_idx=pid, partner_idx=PARTNER[pid],
            bids=self.bids, blinds=self.blinds,
            tricks_won=self.tricks_won, played_cards=self.played_cards,
            rules=self.rules, past_tricks=self.past_tricks,
        )
        card = self.seat_strategies[pid].play(ctx)
        legal = legal_cards(self.hands[pid], self.lead_suit, self.spades_broken)
        if card not in legal:
            card = legal[0]
        self._play_card(pid, card)

    def _play_card(self, pid: int, card: Card) -> None:
        self.hands[pid].remove(card)
        self.trick.append((pid, card))
        if self.lead_suit is None:
            self.lead_suit = card.suit
        if card.suit == "S":
            self.spades_broken = True
        self.hand_log.append(
            HandLogEntry(kind="play", seat=pid, card=card_to_str(card))
        )

    def _finish_trick(self) -> None:
        winner = self.trick[_winning_card(self.trick, self.lead_suit)][0]
        for _, c in self.trick:
            self.played_cards.append(c)
        self.past_tricks.append({
            "leader": self.leader,
            "lead_suit": self.lead_suit,
            "plays": list(self.trick),
            "winner": winner,
        })
        self.tricks_won[winner] += 1
        self.hand_log.append(
            HandLogEntry(kind="trick_end", winner=winner,
                         tricks_won=list(self.tricks_won))
        )
        self.last_trick_winner = winner
        self.leader = winner
        # On the last trick of the hand, keep state.trick populated so the
        # client can still show the final 4 cards alongside the hand score.
        # _new_hand clears everything when the next hand starts.
        is_last = (self.trick_idx + 1 >= 13)
        if not is_last:
            self.trick = []
            self.lead_suit = None
        self.trick_idx += 1

    def _finish_hand(self) -> None:
        delta, new_bags, _summary = score_hand(
            self.bids, self.blinds, self.tricks_won, self.team_bags, self.rules
        )
        self.team_scores[0] += delta[0]
        self.team_scores[1] += delta[1]
        self.team_bags[0] = new_bags[0]
        self.team_bags[1] = new_bags[1]
        self.hands_played += 1
        # Record each player's hand for the end-of-game stats screen.
        team_contract = [
            self.bids[0] + self.bids[2],
            self.bids[1] + self.bids[3],
        ]
        team_tricks = [
            self.tricks_won[0] + self.tricks_won[2],
            self.tricks_won[1] + self.tricks_won[3],
        ]
        team_bags_earned = [
            max(0, team_tricks[0] - team_contract[0]),
            max(0, team_tricks[1] - team_contract[1]),
        ]
        for seat in range(4):
            team = seat % 2
            self.player_hands[seat].append({
                "bid": self.bids[seat],
                "tricks": self.tricks_won[seat],
                "blind": self.blinds[seat],
                "team_made": team_tricks[team] >= team_contract[team],
                "team_bags_earned": team_bags_earned[team],
            })
        self.rounds.append({
            "hand": self.hands_played,
            "team_delta": list(delta),
            "team_scores": list(self.team_scores),
            "team_bags": list(self.team_bags),
        })
        hr_dict = {
            "bids": self.bids, "blinds": self.blinds,
            "tricks_won": self.tricks_won, "team_delta": delta,
            "team_bags_after": list(self.team_bags),
            "team_scores": list(self.team_scores),
        }
        for s in self.seat_strategies[1:]:
            if s and s.on_hand_end is not None:
                try:
                    s.on_hand_end(hr_dict)
                except Exception:
                    pass
        self.hand_log.append(HandLogEntry(
            kind="hand_end",
            team_delta=delta,
            team_scores=list(self.team_scores),
            team_bags=list(self.team_bags),
            tricks_won=list(self.tricks_won),
        ))
        self.phase = "hand_end"
        self.next_to_act = None
