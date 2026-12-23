#!/usr/bin/env python3
"""Single-player Spades simulator: human vs 3 AI, with stat tracking."""
from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

SUITS = ["C", "D", "H", "S"]
SUIT_NAMES = {"C": "\u2663", "D": "\u2666", "H": "\u2665", "S": "\u2660"}
RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "T", "J", "Q", "K", "A"]
RANK_VAL = {r: i for i, r in enumerate(RANKS)}

# ANSI colors
RESET = "\033[0m"
BOLD = "\033[1m"
SUIT_COLOR = {"H": "\033[31m", "D": "\033[31m", "S": "\033[97m", "C": "\033[97m"}
PLAYER_COLOR = {
    0: "\033[96m",  # You - bright cyan
    1: "\033[95m",  # West - bright magenta
    2: "\033[92m",  # Partner - bright green
    3: "\033[93m",  # East - bright yellow
}


def c_player(pid: int) -> str:
    return f"{PLAYER_COLOR[pid]}{BOLD}{PLAYER_NAMES[pid]}{RESET}"


def c_card_text(card: "Card") -> str:
    return f"{SUIT_COLOR[card.suit]}{card}{RESET}"

STATS_PATH = Path.home() / "spades" / "stats.json"
SETTINGS_PATH = Path.home() / "spades" / "settings.json"

DEFAULT_SETTINGS: dict = {
    "difficulty": "hard",            # easy | medium | hard | expert  -- drives opponents
    "partner_style": "match",        # match | aggressive | conservative | ev | strong
    "track_stats": True,
    "rules": {
        "target_score": 500,
        "bag_penalty_threshold": 10,
        "bag_penalty": 100,
        "blind_multiplier": 2,       # applied to non-nil blind contract made/lost
        "blind_nil_multiplier": 2,   # applied to blind nil made/lost (base 100)
        "nil_value": 100,            # points for made nil (lost if failed)
        "bag_value": 1,              # points per overtrick bag
    },
}

DIFFICULTY_NOISE = {"easy": 0.5, "medium": 0.2, "hard": 0.0, "expert": 0.0}


@dataclass(frozen=True)
class Card:
    rank: str
    suit: str

    def __str__(self) -> str:
        return f"{self.rank}{SUIT_NAMES[self.suit]}"

    @property
    def val(self) -> int:
        return RANK_VAL[self.rank]


def new_deck() -> list[Card]:
    return [Card(r, s) for s in SUITS for r in RANKS]


def sort_hand(hand: list[Card]) -> list[Card]:
    order = {"S": 0, "H": 1, "C": 2, "D": 3}
    return sorted(hand, key=lambda c: (order[c.suit], -c.val))


def fmt_hand(hand: list[Card]) -> str:
    by_suit: dict[str, list[Card]] = {s: [] for s in SUITS}
    for c in hand:
        by_suit[c.suit].append(c)
    parts = []
    for s in ["S", "H", "C", "D"]:
        cards = sorted(by_suit[s], key=lambda c: -c.val)
        if cards:
            body = SUIT_NAMES[s] + " " + " ".join(c.rank for c in cards)
            parts.append(f"{SUIT_COLOR[s]}{body}{RESET}")
    return "   ".join(parts)


def card_art(card: Card) -> list[str]:
    r = "10" if card.rank == "T" else card.rank
    s = SUIT_NAMES[card.suit]
    col = SUIT_COLOR[card.suit]
    cs = f"{col}{s}{RESET}"
    cr = f"{col}{r}{RESET}"
    # Inner width 5 (plain). Top-left and bottom-right labels, with colored substitutions.
    top_label = f"{r}{s}"
    bot_label = f"{s}{r}"
    top_pad = " " * (5 - len(top_label))
    bot_pad = " " * (5 - len(bot_label))
    top = f"{cr}{cs}{top_pad}"
    bot = f"{bot_pad}{cs}{cr}"
    return [
        "┌─────┐",
        f"│{top}│",
        "│     │",
        f"│{bot}│",
        "└─────┘",
    ]


def render_hand(hand: list[Card]) -> str:
    """Multi-line ASCII art for a hand, grouped by suit."""
    by_suit: dict[str, list[Card]] = {s: [] for s in SUITS}
    for c in hand:
        by_suit[c.suit].append(c)
    ordered: list[Card] = []
    for s in ["S", "H", "C", "D"]:
        ordered.extend(sorted(by_suit[s], key=lambda c: -c.val))
    if not ordered:
        return "(empty)"
    rows = [card_art(c) for c in ordered]
    lines = []
    for i in range(5):
        lines.append(" ".join(row[i] for row in rows))
    return "\n".join(lines)


def render_trick(trick: list[tuple[int, Card]]) -> str:
    """Render the trick as a cross: Partner (N), West (W), East (E), You (S)."""
    plays: dict[int, Card] = {pid: c for pid, c in trick}
    EMPTY = ["       "] * 5  # 7-wide blank card slot

    def slot(pid: int) -> list[str]:
        return card_art(plays[pid]) if pid in plays else EMPTY

    n_art = slot(2)
    w_art = slot(1)
    e_art = slot(3)
    s_art = slot(0)

    W = 40  # total visual width

    def center_plain(text: str, plain_len: int) -> str:
        pad = max(0, W - plain_len)
        left = pad // 2
        right = pad - left
        return " " * left + text + " " * right

    def label(pid: int) -> tuple[str, int]:
        plain = PLAYER_NAMES[pid]
        return f"{PLAYER_COLOR[pid]}{BOLD}{plain}{RESET}", len(plain)

    lines: list[str] = []
    # North (Partner)
    lbl, n = label(2)
    lines.append(center_plain(lbl, n))
    for row in n_art:
        lines.append(center_plain(row, 7))
    lines.append("")
    # West + East labels on a row
    w_lbl, wn = label(1)
    e_lbl, en = label(3)
    gap_lbl = max(1, W - wn - en)
    lines.append(w_lbl + " " * gap_lbl + e_lbl)
    # West + East cards side by side, with partner-card-sized gap in the middle
    gap_card = max(1, W - 14)
    for i in range(5):
        lines.append(w_art[i] + " " * gap_card + e_art[i])
    lines.append("")
    # South (You)
    for row in s_art:
        lines.append(center_plain(row, 7))
    lbl, n = label(0)
    lines.append(center_plain(lbl, n))
    return "\n".join(lines)


# --------------------- AI ---------------------

def estimate_tricks(hand: list[Card]) -> int:
    """Simple trick estimator for bidding."""
    spades = sorted([c for c in hand if c.suit == "S"], key=lambda c: -c.val)
    n_spades = len(spades)
    tricks = 0.0
    # High spades
    for c in spades:
        if c.rank == "A":
            tricks += 1
        elif c.rank == "K":
            tricks += 0.9
        elif c.rank == "Q":
            tricks += 0.6
        elif c.rank == "J":
            tricks += 0.3
    # Length bonus for spades
    if n_spades > 4:
        tricks += (n_spades - 4) * 0.8
    # Off-suit high cards
    for s in ["C", "D", "H"]:
        off = [c for c in hand if c.suit == s]
        off_sorted = sorted(off, key=lambda c: -c.val)
        if off_sorted and off_sorted[0].rank == "A":
            tricks += 0.85
        if len(off_sorted) >= 2 and off_sorted[0].rank == "A" and off_sorted[1].rank == "K":
            tricks += 0.6
        elif off_sorted and off_sorted[0].rank == "K" and len(off_sorted) > 1:
            tricks += 0.4
        # Void/singleton after a spade: potential ruff
        if len(off) <= 1 and n_spades >= 2:
            tricks += 0.3
    return max(1, min(13, round(tricks)))


def spades_online_bid(
    hand: list[Card],
    score_self: int,
    score_opp: int,
    difficulty: str = "hard",
    partner_bid: Optional[int] = None,
) -> tuple[int, bool]:
    """Port of online-spades.com SimpleBrain.bid + $canBidNil + blind-nil roll."""
    spades_cards = [c for c in hand if c.suit == "S"]
    e = len(spades_cards)
    has_a_s = any(c.rank == "A" for c in spades_cards)
    has_k_s = any(c.rank == "K" for c in spades_cards)

    def short_suit_count() -> int:
        n = 0
        for s in ["C", "D", "H"]:
            if sum(1 for c in hand if c.suit == s) <= 2:
                n += 1
        return n

    r = 0
    if has_a_s:
        r += 1
        e -= 1
    if has_k_s:
        r += 1
        e -= 1
    r += sum(1 for c in hand if c.suit != "S" and c.rank == "A")
    r += sum(1 for c in hand if c.suit != "S" and c.rank == "K")
    r += len(spades_cards) // 3  # floor(total spades / 3), uses original count
    if e >= 5:
        r += short_suit_count()

    # Blind nil: 1% chance if nil is allowed by difficulty
    can_bid_nil = True
    if difficulty == "hard":
        can_bid_nil = (score_opp - score_self) > 200
    if can_bid_nil and random.random() < 0.01:
        return (0, True)
    # Enforce the online-spades 'hard' restriction: if canBidNil false, lift zero bids to 1
    if not can_bid_nil and r == 0:
        r = 1
    # Cap team total at 13 (spades-online does this)
    if partner_bid is not None and partner_bid > 0 and r + partner_bid > 13:
        r = max(1, 13 - partner_bid)
    return (r, False)


def ai_bid(
    hand: list[Card],
    score_self: int,
    score_opp: int,
    difficulty: str = "hard",
    aggressiveness: float = 1.0,
    style: str = "aggressive",
    is_first_bidder: bool = False,
    is_last_bidder: bool = False,
    partner_bid: Optional[int] = None,
    partner_blind: bool = False,
    opp_bids: Optional[list[int]] = None,
) -> tuple[int, bool]:
    """Return (bid, blind). Aggressiveness scales nil/blind probabilities (aggressive style only)."""
    if style == "spades-online":
        return spades_online_bid(hand, score_self, score_opp, difficulty, partner_bid)
    noise = DIFFICULTY_NOISE.get(difficulty, 0.0)
    behind = score_opp - score_self
    opp_bids = opp_bids or []
    partner_nilled = partner_bid == 0 and not partner_blind
    partner_blind_nilled = partner_bid == 0 and partner_blind
    opp_nilled = any(b == 0 for b in opp_bids)
    team_partner_committed = partner_bid if partner_bid is not None else 0

    def chance(p: float) -> bool:
        return random.random() < min(1.0, p * aggressiveness)

    # Blind bidding — only from the last bidder (dealer seat), who can see all prior bids
    # and reason about how many tricks are "left on the table".
    if is_last_bidder:
        team_committed = (partner_bid or 0) + sum(1 for b in opp_bids if b > 0) * 0  # only partner counts toward team
        # "Left on table" = total tricks (13) - everyone's committed bids (not counting nils as tricks)
        committed_total = (partner_bid or 0) + sum(b for b in opp_bids if b > 0)
        tricks_left = max(0, 13 - committed_total)

        def blind_nil_ok() -> bool:
            if partner_bid == 0 or opp_nilled:
                return False
            return True

        if behind >= 100 and chance(0.35):
            if blind_nil_ok() and chance(0.25):
                return (0, True)
            # Aggressive: claim all remaining
            target = max(4, tricks_left)
            return (min(13 - (partner_bid or 0), target), True)
        if behind >= 50 and chance(0.18):
            target = max(4, tricks_left - 1)
            return (min(13 - (partner_bid or 0), target), True)
        if chance(0.04):
            if blind_nil_ok() and chance(0.15):
                return (0, True)
            target = max(4, tricks_left - 1)
            return (min(13 - (partner_bid or 0), target), True)

    # Nil consideration: score danger points, lower = safer nil
    spades = [c for c in hand if c.suit == "S"]
    n_spades = len(spades)
    highest_spade = max((c.val for c in spades), default=-1)

    danger = 0
    # High spades (hard to duck once trumping starts)
    if highest_spade >= RANK_VAL["A"]:
        danger += 4
    elif highest_spade >= RANK_VAL["Q"]:
        danger += 2
    elif highest_spade == RANK_VAL["J"]:
        danger += 1
    # Length in spades
    if n_spades >= 5:
        danger += 3
    elif n_spades == 4:
        danger += 1
    # Off-suit risks
    for s in ["C", "D", "H"]:
        off = sorted([c for c in hand if c.suit == s], key=lambda c: -c.val)
        if not off:
            continue
        # Ace: harder to duck in short suits
        if off[0].rank == "A":
            danger += 2 if len(off) <= 2 else 1
        elif off[0].rank == "K":
            danger += 1 if len(off) <= 1 else 0
        # Lone high card can be forced to win
        if len(off) == 1 and off[0].val >= RANK_VAL["T"]:
            danger += 1

    # Nil consideration, moderate — suppressed if partner or an opponent already nilled
    nil_allowed = partner_bid != 0 and not opp_nilled
    threshold = 4 if behind >= 100 else 3
    if danger <= 1:
        prob = 0.8
    elif danger <= 2:
        prob = 0.55
    elif danger <= 3:
        prob = 0.35
    else:
        prob = 0.2

    if nil_allowed and danger <= threshold and chance(prob):
        return (0, False)

    bid = estimate_tricks(hand)
    if noise > 0 and random.random() < noise:
        bid = max(1, min(13, bid + random.choice([-2, -1, 1, 2])))

    # Partner shading — if partner already bid high, scale my bid down to avoid overlap
    if partner_bid is not None and partner_bid >= 5:
        bid = max(1, bid - 1)
    # Partner nilled — I'm the covering partner; ensure a non-trivial bid
    if partner_nilled or partner_blind_nilled:
        bid = max(bid, 3)
    # Opponent nilled — never bid nil, and shade slightly up (their partner will try to cover)
    if opp_nilled:
        bid = max(1, bid)
    # Team cap at 13
    if partner_bid is not None and partner_bid > 0 and bid + partner_bid > 13:
        bid = max(1, 13 - partner_bid)
    return (bid, False)


def legal_cards(hand: list[Card], lead_suit: Optional[str], spades_broken: bool) -> list[Card]:
    if lead_suit is None:
        # Leading
        non_spades = [c for c in hand if c.suit != "S"]
        if not spades_broken and non_spades:
            return non_spades
        return list(hand)
    # Following
    on_suit = [c for c in hand if c.suit == lead_suit]
    if on_suit:
        return on_suit
    return list(hand)


def can_win_suit(card: Card, hand: list[Card], played: list[Card]) -> bool:
    """True if every higher-ranked card of card.suit is accounted for (in hand or memory)."""
    higher_outstanding = 0
    for r, v in RANK_VAL.items():
        if v <= card.val:
            continue
        found = any(c.rank == r and c.suit == card.suit for c in hand) or \
                any(c.rank == r and c.suit == card.suit for c in played)
        if not found:
            higher_outstanding += 1
    return higher_outstanding == 0


def ai_play(
    hand: list[Card],
    trick: list[tuple[int, Card]],
    lead_suit: Optional[str],
    spades_broken: bool,
    player_idx: int,
    bids: list[int],
    tricks_won: list[int],
    partner_idx: int,
    difficulty: str = "hard",
    played_cards: Optional[list[Card]] = None,
) -> Card:
    played = played_cards or []
    legal = legal_cards(hand, lead_suit, spades_broken)
    if len(legal) == 1:
        return legal[0]
    noise = DIFFICULTY_NOISE.get(difficulty, 0.0)
    if noise > 0 and random.random() < noise:
        return random.choice(legal)

    my_bid = bids[player_idx]
    partner_bid = bids[partner_idx]
    my_tricks = tricks_won[player_idx]
    partner_tricks = tricks_won[partner_idx]

    OPP = [p for p in range(4) if p != player_idx and p != partner_idx]
    active_nil_opps = [p for p in OPP if bids[p] == 0 and tricks_won[p] == 0]
    partner_active_nil = bids[partner_idx] == 0 and tricks_won[partner_idx] == 0
    i_am_nil = my_bid == 0

    def lowest(cards: list[Card]) -> Card:
        return min(cards, key=lambda c: (c.val, 1 if c.suit == "S" else 0))

    def highest(cards: list[Card]) -> Card:
        return max(cards, key=lambda c: c.val)

    on_suit = [c for c in legal if c.suit == lead_suit] if lead_suit else []
    non_spades_legal = [c for c in legal if c.suit != "S"]
    spades_legal = [c for c in legal if c.suit == "S"]

    cur_winner_card = None
    cur_winner_pid = None
    if trick:
        off = _winning_card(trick, lead_suit)  # type: ignore[arg-type]
        cur_winner_pid, cur_winner_card = trick[off]

    def try_beat_on_suit() -> Optional[Card]:
        """Minimum on-suit card that beats the current winner, or None."""
        if not on_suit or cur_winner_card is None:
            return None
        if cur_winner_card.suit != lead_suit:
            return None  # a spade already trumped — on-suit can't beat it
        better = [c for c in on_suit if c.val > cur_winner_card.val]
        if not better:
            return None
        return min(better, key=lambda c: c.val)

    # 1. My own nil — dump the highest card that is still guaranteed to lose this trick,
    #    or the lowest overall if nothing is safe.
    if i_am_nil:
        if on_suit and cur_winner_card is not None:
            # Highest in-suit card below the current winner (if winner is on-suit) is a safe ditch
            if cur_winner_card.suit == lead_suit:
                safe = [c for c in on_suit if c.val < cur_winner_card.val]
                if safe:
                    return highest(safe)
            return lowest(on_suit)
        if not trick:
            # Leading on nil: lead the lowest non-spade
            pool = non_spades_legal or legal
            return lowest(pool)
        # Void in lead suit — dump highest non-spade (don't trump), else lowest spade
        if non_spades_legal:
            return highest(non_spades_legal)
        return lowest(legal)

    # 2. Partner is going nil and still clean — cover hard.
    if partner_active_nil:
        if not trick:
            # Leading: burn opponents' highs. Lead highest non-spade first.
            if non_spades_legal:
                return highest(non_spades_legal)
            return highest(legal)
        # Following: try to take the trick ourselves so partner doesn't have to.
        if on_suit:
            winner = try_beat_on_suit()
            if winner is not None:
                return winner
            # Can't beat the current winner — save the high card
            return lowest(on_suit)
        # Void: try to trump
        if spades_legal:
            if cur_winner_card is not None and cur_winner_card.suit == "S":
                better = [c for c in spades_legal if c.val > cur_winner_card.val]
                return highest(better) if better else lowest(legal)
            return highest(spades_legal)
        return lowest(legal)

    # 3. Opponent going nil — try to force a trick on them.
    if active_nil_opps:
        played_pids_this_trick = {p for p, _ in trick}
        nil_opp_pending = any(p not in played_pids_this_trick for p in active_nil_opps)
        nil_opp_currently_winning = cur_winner_pid in active_nil_opps

        if nil_opp_currently_winning:
            # Let the nil opp keep winning this trick — this BREAKS their nil.
            # Play the lowest safe card so we don't waste a winner.
            if on_suit:
                return lowest(on_suit)
            if non_spades_legal:
                return lowest(non_spades_legal)
            return lowest(legal)

        if not trick:
            # Leading with nil opp(s) still to play: lead a high-but-not-ace card
            # in a suit where nil opp must follow. K/Q/J are forcing cards.
            forcing = [c for c in non_spades_legal if c.rank in ("K", "Q", "J")]
            if forcing:
                return highest(forcing)
            if non_spades_legal:
                # Lead a middle card to force nil opp to pick something
                return highest(non_spades_legal)
            # Fall through to normal spade lead
        elif nil_opp_pending and on_suit:
            # Following, nil opp hasn't played yet: raise the bar — play the minimum
            # card that beats the current winner. If we can't beat it, DON'T waste a
            # high card; play lowest on-suit instead.
            winner = try_beat_on_suit()
            if winner is not None:
                # Use the highest we could play but still safely below our winners?
                # Actually to force nil opp, playing high is fine — play highest.
                return highest(on_suit)
            return lowest(on_suit)
        elif nil_opp_pending and not on_suit:
            # Void and nil opp still to play: dump highest non-spade (don't waste spade)
            if non_spades_legal:
                return highest(non_spades_legal)

    # 4. Normal play with memory
    need = my_bid - my_tricks
    team_need = (my_bid + partner_bid) - (my_tricks + partner_tricks)
    partner_winning = cur_winner_pid == partner_idx

    if lead_suit is None:
        # Leading
        if need > 0 and team_need > 0:
            # Try to find a guaranteed winner (uses memory)
            non_sp_winners = [c for c in non_spades_legal if can_win_suit(c, hand, played)]
            if non_sp_winners:
                return highest(non_sp_winners)
            if non_spades_legal:
                return highest(non_spades_legal)
            return lowest(legal)
        # Already met contract — avoid bags
        return lowest(legal)

    # Following
    if on_suit:
        if partner_winning:
            return lowest(on_suit)
        if need > 0 and cur_winner_card is not None:
            if cur_winner_card.suit == lead_suit:
                better = [c for c in on_suit if c.val > cur_winner_card.val]
                if better:
                    return min(better, key=lambda c: c.val)
            return lowest(on_suit)
        return lowest(on_suit)
    # Void in lead suit
    if spades_legal and need > 0 and not partner_winning:
        if cur_winner_card is not None and cur_winner_card.suit == "S":
            better = [c for c in spades_legal if c.val > cur_winner_card.val]
            if better:
                return min(better, key=lambda c: c.val)
            return lowest(legal)
        return min(spades_legal, key=lambda c: c.val)
    # Dump lowest (void and no need to trump)
    if non_spades_legal:
        return highest(non_spades_legal)
    return lowest(legal)


def _winning_card(trick: list[tuple[int, Card]], lead_suit: str) -> int:
    best_idx = 0
    best = trick[0][1]
    for i, (_, c) in enumerate(trick[1:], start=1):
        if c.suit == "S" and best.suit != "S":
            best = c
            best_idx = i
        elif c.suit == best.suit and c.val > best.val:
            best = c
            best_idx = i
    return best_idx


# --------------------- Stats ---------------------

def load_stats() -> dict:
    if STATS_PATH.exists():
        return json.loads(STATS_PATH.read_text())
    return {
        "games_played": 0,
        "games_won": 0,
        "hands_played": 0,
        "bids_made": 0,
        "bids_set": 0,
        "nil_attempts": 0,
        "nil_made": 0,
        "blind_attempts": 0,
        "blind_made": 0,
        "blind_nil_attempts": 0,
        "blind_nil_made": 0,
        "total_bags": 0,
        "total_tricks_bid": 0,
        "total_tricks_taken": 0,
    }


def save_stats(stats: dict) -> None:
    STATS_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATS_PATH.write_text(json.dumps(stats, indent=2))


def print_stats(stats: dict) -> None:
    def pct(a: int, b: int) -> str:
        return f"{100*a/b:.1f}%" if b else "n/a"

    print("\n===== Lifetime Stats =====")
    print(f"Games: {stats['games_won']}/{stats['games_played']} won ({pct(stats['games_won'], stats['games_played'])})")
    print(f"Hands played: {stats['hands_played']}")
    print(f"Contracts made: {stats['bids_made']}/{stats['bids_made']+stats['bids_set']} ({pct(stats['bids_made'], stats['bids_made']+stats['bids_set'])})")
    print(f"Nil: {stats['nil_made']}/{stats['nil_attempts']} ({pct(stats['nil_made'], stats['nil_attempts'])})")
    print(f"Blind bids: {stats['blind_made']}/{stats['blind_attempts']} ({pct(stats['blind_made'], stats['blind_attempts'])})")
    print(f"Blind nil: {stats['blind_nil_made']}/{stats['blind_nil_attempts']} ({pct(stats['blind_nil_made'], stats['blind_nil_attempts'])})")
    print(f"Bags taken: {stats['total_bags']}")
    if stats['hands_played']:
        avg_bid = stats['total_tricks_bid'] / stats['hands_played']
        avg_took = stats['total_tricks_taken'] / stats['hands_played']
        print(f"Avg bid: {avg_bid:.2f}, avg tricks taken: {avg_took:.2f}")
    print("==========================\n")


# --------------------- Game ---------------------

PLAYER_NAMES = ["You", "West (AI)", "Partner (AI)", "East (AI)"]
# Seating: 0=You (South), 1=West, 2=Partner (North), 3=East
# Teams: {0,2} and {1,3}
TEAM_OF = {0: 0, 2: 0, 1: 1, 3: 1}
PARTNER = {0: 2, 2: 0, 1: 3, 3: 1}


class QuitGame(Exception):
    """Raised when the user types 'quit' at any prompt."""


def ask(prompt: str) -> str:
    s = input(prompt).strip()
    if s.lower() in ("quit", "exit"):
        raise QuitGame()
    return s


def prompt_int(prompt: str, lo: int, hi: int) -> int:
    while True:
        s = ask(prompt)
        try:
            v = int(s)
            if lo <= v <= hi:
                return v
        except ValueError:
            pass
        print(f"  Please enter an integer between {lo} and {hi} (or 'quit').")


def human_bid(hand: list[Card], team_scores: list[int]) -> tuple[int, bool]:
    print("\nBidding phase.")
    print(f"  Your team: {team_scores[0]}    Opponents: {team_scores[1]}")
    while True:
        choice = ask("Bid (b)lind without looking, or (l)ook at hand first? [l/b] (or 'quit'): ").lower()
        if choice in ("l", "b", ""):
            break
    if choice == "b":
        bid = prompt_int("  Blind bid (0-13, 0 = blind nil): ", 0, 13)
        return bid, True
    print("\nYour hand:")
    print(render_hand(hand))
    print("  " + fmt_hand(hand))
    bid = prompt_int("  Your bid (0-13, 0 = nil): ", 0, 13)
    return bid, False


def human_play(hand: list[Card], trick: list[tuple[int, Card]], lead_suit: Optional[str], spades_broken: bool) -> Card:
    legal = legal_cards(hand, lead_suit, spades_broken)
    print("\n  Current trick:" + ("  (you lead)" if not trick else ""))
    print(render_trick(trick))
    print("\n  Your hand:")
    print(render_hand(hand))
    print("  " + fmt_hand(hand))
    legal_strs = [str(c) for c in legal]
    print("  Legal: " + " ".join(legal_strs))
    while True:
        s = ask("  Play card (e.g. AS, TH, 2C) or 'quit': ").upper()
        if len(s) >= 2:
            rank, suit = s[0], s[-1]
            if rank == "1" and s[:2] == "10":
                rank = "T"
            for c in legal:
                if c.rank == rank and c.suit == suit:
                    return c
        print("    Invalid or illegal card.")


def play_trick(
    hands: list[list[Card]],
    leader: int,
    spades_broken: bool,
    bids: list[int],
    blinds: list[bool],
    tricks_won: list[int],
    difficulty: str = "hard",
    played_cards: Optional[list[Card]] = None,
    team_scores: Optional[list[int]] = None,
    team_bags: Optional[list[int]] = None,
    seat_strategies: Optional[dict] = None,
    rules: Optional[dict] = None,
    past_tricks: Optional[list] = None,
) -> tuple[int, bool]:
    from strategies import PlayContext  # lazy import to avoid circular
    status_parts = []
    for p in range(4):
        tag = "B" if blinds[p] else ""
        status_parts.append(f"{c_player(p)}: {tricks_won[p]}/{bids[p]}{tag}")
    print("  " + " | ".join(status_parts))
    if team_scores is not None and team_bags is not None:
        print(f"  Your team: {team_scores[0]} pts, {team_bags[0]} bags  |  Opponents: {team_scores[1]} pts, {team_bags[1]} bags")
    trick: list[tuple[int, Card]] = []
    lead_suit: Optional[str] = None
    for i in range(4):
        pid = (leader + i) % 4
        if pid == 0:
            card = human_play(hands[pid], trick, lead_suit, spades_broken)
        elif seat_strategies is not None and pid in seat_strategies:
            ctx = PlayContext(
                hand=hands[pid], trick=trick, lead_suit=lead_suit,
                spades_broken=spades_broken, player_idx=pid,
                partner_idx=PARTNER[pid], bids=bids, blinds=blinds,
                tricks_won=tricks_won, played_cards=played_cards or [],
                rules=rules or {},
                past_tricks=past_tricks or [],
            )
            card = seat_strategies[pid].play(ctx)
            # Safety net: fall back to any legal card if strategy misfires.
            legal = legal_cards(hands[pid], lead_suit, spades_broken)
            if card not in legal:
                card = legal[0]
        else:
            card = ai_play(
                hands[pid], trick, lead_suit, spades_broken,
                pid, bids, tricks_won, PARTNER[pid], difficulty,
                played_cards=played_cards,
            )
        hands[pid].remove(card)
        trick.append((pid, card))
        if lead_suit is None:
            lead_suit = card.suit
        if card.suit == "S":
            spades_broken = True
        if pid != 0:
            print(f"  {c_player(pid)} plays {c_card_text(card)}")
    winner_offset = _winning_card(trick, lead_suit)  # type: ignore[arg-type]
    winner = trick[winner_offset][0]
    print("\n  Final trick:")
    print(render_trick(trick))
    verb = "win" if winner == 0 else "wins"
    print(f"\n  -> {c_player(winner)} {verb} the trick.\n")
    if past_tricks is not None:
        past_tricks.append({
            "leader": leader,
            "lead_suit": lead_suit,
            "plays": list(trick),
            "winner": winner,
        })
    return winner, spades_broken


def score_hand(
    bids: list[int],
    blinds: list[bool],
    tricks: list[int],
    bag_totals: list[int],
    rules: dict,
) -> tuple[list[int], list[int], dict]:
    """Return (team_delta, new_bag_totals, hand_summary)."""
    team_delta = [0, 0]
    new_bags = list(bag_totals)
    summary: dict = {"teams": []}
    for team in (0, 1):
        members = [i for i in range(4) if TEAM_OF[i] == team]
        p1, p2 = members
        contract_bid = 0
        contract_tricks = 0
        delta = 0
        for p in (p1, p2):
            if bids[p] == 0:
                # Nil: individual contract, unchanged.
                mult = rules["blind_nil_multiplier"] if blinds[p] else 1
                if tricks[p] == 0:
                    delta += rules["nil_value"] * mult
                else:
                    delta -= rules["nil_value"] * mult
            elif blinds[p]:
                # Blind (non-nil): scored INDIVIDUALLY at 2x. The blind
                # bid still contributes to the team contract (and tricks
                # to the team total) — the bonus/penalty here is on top.
                if tricks[p] >= bids[p]:
                    delta += 10 * bids[p] * rules["blind_multiplier"]
                else:
                    delta -= 10 * bids[p] * rules["blind_multiplier"]
                contract_bid += bids[p]
                contract_tricks += tricks[p]
            else:
                contract_bid += bids[p]
                contract_tricks += tricks[p]
        # Nil-bidder's tricks become bags for the contract team (standard rule).
        extra_from_nil = sum(tricks[p] for p in (p1, p2) if bids[p] == 0)
        if contract_bid > 0:
            if contract_tricks >= contract_bid:
                overtricks = contract_tricks - contract_bid + extra_from_nil
                delta += 10 * contract_bid
                delta += overtricks * rules["bag_value"]
                new_bags[team] += overtricks
            else:
                delta -= 10 * contract_bid
        else:
            new_bags[team] += extra_from_nil
        while new_bags[team] >= rules["bag_penalty_threshold"]:
            delta -= rules["bag_penalty"]
            new_bags[team] -= rules["bag_penalty_threshold"]
        team_delta[team] = delta
        summary["teams"].append({
            "players": [PLAYER_NAMES[p] for p in members],
            "bids": [bids[p] for p in members],
            "blinds": [blinds[p] for p in members],
            "tricks": [tricks[p] for p in members],
            "delta": delta,
        })
    return team_delta, new_bags, summary


def update_human_stats(stats: dict, bid: int, blind: bool, partner_bid: int, partner_tricks: int, my_tricks: int, team_made: bool, team_bags_added: int) -> None:
    stats["hands_played"] += 1
    stats["total_tricks_bid"] += bid
    stats["total_tricks_taken"] += my_tricks
    stats["total_bags"] += team_bags_added
    if bid == 0:
        if blind:
            stats["blind_nil_attempts"] += 1
            if my_tricks == 0:
                stats["blind_nil_made"] += 1
        else:
            stats["nil_attempts"] += 1
            if my_tricks == 0:
                stats["nil_made"] += 1
    else:
        if blind:
            stats["blind_attempts"] += 1
            if team_made:
                stats["blind_made"] += 1
    # Contract tracking (team-level, for the contract portion the human contributed to)
    if bid > 0 or partner_bid > 0:
        if team_made:
            stats["bids_made"] += 1
        else:
            stats["bids_set"] += 1


def play_hand(dealer: int, team_scores: list[int], team_bags: list[int], stats: dict, settings: dict, seat_strategies: Optional[dict] = None) -> None:
    from strategies import build_seat_strategies, BidContext
    difficulty = settings["difficulty"]
    partner_style = settings.get("partner_style", "match")
    rules = settings["rules"]
    if seat_strategies is None:
        seat_strategies = build_seat_strategies(difficulty, partner_style)
    deck = new_deck()
    random.shuffle(deck)
    hands = [sort_hand(deck[i*13:(i+1)*13]) for i in range(4)]

    print("\n" + "=" * 50)
    print(f"New hand. Dealer: {PLAYER_NAMES[dealer]}")
    print(f"Score: Your team {team_scores[0]}  |  Opponents {team_scores[1]}")
    print(f"Bags:  Your team {team_bags[0]}   |  Opponents {team_bags[1]}")
    print("=" * 50)

    bids = [0] * 4
    blinds = [False] * 4
    has_bid: set[int] = set()
    first = (dealer + 1) % 4
    for i in range(4):
        pid = (first + i) % 4
        if pid == 0:
            bid, blind = human_bid(hands[pid], team_scores)
        else:
            partner_p = PARTNER[pid]
            opp_ps = [p for p in range(4) if p != pid and p != partner_p]
            pbid = bids[partner_p] if partner_p in has_bid else None
            pblind = blinds[partner_p] if partner_p in has_bid else False
            o_bids = [bids[p] for p in opp_ps if p in has_bid]
            ctx = BidContext(
                hand=hands[pid], player_idx=pid, partner_idx=partner_p,
                is_first_bidder=(i == 0), is_last_bidder=(i == 3),
                partner_bid=pbid, partner_blind=pblind, opp_bids=o_bids,
                team_score=team_scores[TEAM_OF[pid]],
                opp_score=team_scores[1 - TEAM_OF[pid]],
                rules=rules,
                team_bags=team_bags[TEAM_OF[pid]],
                opp_bags=team_bags[1 - TEAM_OF[pid]],
            )
            bid, blind = seat_strategies[pid].bid(ctx)
            tag = " (BLIND)" if blind else ""
            print(f"  {c_player(pid)} bids {bid}{tag}")
        bids[pid] = bid
        blinds[pid] = blind
        has_bid.add(pid)

    print("\nAll bids:")
    for p in range(4):
        tag = " BLIND" if blinds[p] else ""
        print(f"  {c_player(p)}: {bids[p]}{tag}")

    # Play 13 tricks
    tricks_won = [0] * 4
    leader = first
    spades_broken = False
    played_cards: list[Card] = []
    past_tricks: list[dict] = []
    for t in range(13):
        print(f"\nTrick {t+1}:")
        hand_before = {p: list(hands[p]) for p in range(4)}
        winner, spades_broken = play_trick(
            hands, leader, spades_broken, bids, blinds, tricks_won,
            difficulty, played_cards, team_scores, team_bags,
            seat_strategies=seat_strategies, rules=rules,
            past_tricks=past_tricks,
        )
        # Add the cards played this trick to memory
        for p in range(4):
            for c in hand_before[p]:
                if c not in hands[p] and c not in played_cards:
                    played_cards.append(c)
        tricks_won[winner] += 1
        leader = winner

    # Score
    bags_before = list(team_bags)
    delta, new_bags, summary = score_hand(bids, blinds, tricks_won, team_bags, rules)
    team_scores[0] += delta[0]
    team_scores[1] += delta[1]
    team_bags[0] = new_bags[0]
    team_bags[1] = new_bags[1]

    print("\n--- Hand result ---")
    for team in (0, 1):
        s = summary["teams"][team]
        label = "Your team" if team == 0 else "Opponents"
        print(f"  {label}: bids {s['bids']} tricks {s['tricks']} -> {s['delta']:+d}")
    print(f"  Score: Your team {team_scores[0]}  |  Opponents {team_scores[1]}")
    print(f"  Bags:  Your team {team_bags[0]}   |  Opponents {team_bags[1]}")

    # Update human stats
    team_made = delta[0] > 0 or (bids[0] + bids[2] > 0 and (tricks_won[0] + tricks_won[2] - sum(tricks_won[p] for p in (0, 2) if bids[p] == 0)) >= (bids[0] + bids[2] - sum(1 for p in (0, 2) if bids[p] == 0) * 0))  # fallback
    # Cleaner: made if contract tricks >= contract bid (ignoring nils)
    contract_bid = sum(bids[p] for p in (0, 2) if bids[p] > 0)
    contract_tricks = sum(tricks_won[p] for p in (0, 2) if bids[p] > 0)
    team_made = contract_bid > 0 and contract_tricks >= contract_bid
    overtricks_team = max(0, contract_tricks - contract_bid) + sum(tricks_won[p] for p in (0, 2) if bids[p] == 0)
    if settings.get("track_stats", True):
        update_human_stats(
            stats,
            bid=bids[0],
            blind=blinds[0],
            partner_bid=bids[2],
            partner_tricks=tricks_won[2],
            my_tricks=tricks_won[0],
            team_made=team_made,
            team_bags_added=overtricks_team,
        )


def play_game(stats: dict, settings: dict) -> None:
    from strategies import build_seat_strategies
    team_scores = [0, 0]
    team_bags = [0, 0]
    dealer = random.randint(0, 3)
    target = settings["rules"]["target_score"]
    # Build strategies once and fire game-start hooks so stateful strategies
    # reset their per-game observation state. We rebuild per hand inside
    # play_hand (for simplicity of UI flow) but ALSO keep these around for
    # firing per-hand hooks here.
    seat_strategies = build_seat_strategies(settings["difficulty"], settings.get("partner_style", "match"))
    seat_names = ["You"] + [seat_strategies[i].name for i in (1, 2, 3)]
    for s in seat_strategies.values():
        if s.on_game_start is not None:
            s.on_game_start(seat_names)
    try:
        while max(team_scores) < target or team_scores[0] == team_scores[1]:
            bags_before = list(team_bags)
            scores_before = list(team_scores)
            play_hand(dealer, team_scores, team_bags, stats, settings, seat_strategies=seat_strategies)
            hr_dict = {
                "team_scores": list(team_scores),
                "team_bags_after": list(team_bags),
                "team_bags_delta": [team_bags[i] - bags_before[i] for i in range(2)],
                "score_delta": [team_scores[i] - scores_before[i] for i in range(2)],
            }
            for s in seat_strategies.values():
                if s.on_hand_end is not None:
                    try:
                        s.on_hand_end(hr_dict)
                    except Exception:
                        pass
            dealer = (dealer + 1) % 4
    except QuitGame:
        print("\n(Game abandoned. This incomplete game is not counted in stats.)")
        print(f"Score at quit: Your team {team_scores[0]}  |  Opponents {team_scores[1]}")
        if settings.get("track_stats", True):
            save_stats(stats)
        return
    if settings.get("track_stats", True):
        stats["games_played"] += 1
        if team_scores[0] > team_scores[1]:
            stats["games_won"] += 1
    if team_scores[0] > team_scores[1]:
        print("\n*** You win! ***")
    else:
        print("\n*** Opponents win. ***")
    print(f"Final: {team_scores[0]} - {team_scores[1]}")
    if settings.get("track_stats", True):
        save_stats(stats)
    else:
        print("(This game was not tracked in stats.)")


def load_settings() -> dict:
    if SETTINGS_PATH.exists():
        try:
            data = json.loads(SETTINGS_PATH.read_text())
        except Exception:
            data = {}
    else:
        data = {}
    # Merge with defaults, ignoring keys that are no longer in the schema.
    merged = json.loads(json.dumps(DEFAULT_SETTINGS))
    for k, v in data.items():
        if k not in merged:
            continue
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k].update(v)
        else:
            merged[k] = v
    return merged


def save_settings(settings: dict) -> None:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(settings, indent=2))


DIFFICULTY_BLURB = {
    "easy":   "over-eager nils, noisy play, over-bags; beatable",
    "medium": "spades-online: standard rule-based engine",
    "hard":   "adaptive-v11a: smart_play with void-guarded leads",
    "expert": "adaptive-v7: score-adaptive EV nil + strongest bidder (~75% vs spades-online)",
}

PARTNER_BLURB = {
    "match":        "same strategy as the opponents' difficulty",
    "aggressive":   "nils when hand looks safe; standard bidding",
    "conservative": "never nils; plays it safe",
    "ev":           "nil only when model estimates P(success) >= 0.55",
    "strong":       "adaptive-v7 (strongest; independent of difficulty)",
}


def settings_menu(settings: dict) -> None:
    while True:
        print("\n===== Settings =====")
        print(f"  1) Difficulty       : {settings['difficulty']:<9}  [{DIFFICULTY_BLURB[settings['difficulty']]}]")
        print(f"  2) Partner style    : {settings.get('partner_style', 'match'):<9}  [{PARTNER_BLURB[settings.get('partner_style', 'match')]}]")
        print(f"  3) Track stats      : {'yes' if settings['track_stats'] else 'no'}")
        print(f"  4) House rules")
        r = settings["rules"]
        print(f"       target_score         : {r['target_score']}")
        print(f"       bag_penalty_threshold: {r['bag_penalty_threshold']}")
        print(f"       bag_penalty          : {r['bag_penalty']}")
        print(f"       bag_value            : {r['bag_value']}")
        print(f"       nil_value            : {r['nil_value']}")
        print(f"       blind_multiplier     : {r['blind_multiplier']}")
        print(f"       blind_nil_multiplier : {r['blind_nil_multiplier']}")
        print(f"  5) Reset to defaults")
        print(f"  6) Back")
        c = input("> ").strip()
        if c == "1":
            print("    easy    - " + DIFFICULTY_BLURB["easy"])
            print("    medium  - " + DIFFICULTY_BLURB["medium"])
            print("    hard    - " + DIFFICULTY_BLURB["hard"])
            print("    expert  - " + DIFFICULTY_BLURB["expert"])
            v = input("  Difficulty: ").strip().lower()
            if v in ("easy", "medium", "hard", "expert"):
                settings["difficulty"] = v
                save_settings(settings)
            else:
                print("  Invalid.")
        elif c == "2":
            for k, blurb in PARTNER_BLURB.items():
                print(f"    {k:<13} - {blurb}")
            v = input("  Partner style: ").strip().lower()
            if v in PARTNER_BLURB:
                settings["partner_style"] = v
                save_settings(settings)
            else:
                print("  Invalid.")
        elif c == "3":
            v = input("  Track stats? (y/n): ").strip().lower()
            if v in ("y", "yes"):
                settings["track_stats"] = True
                save_settings(settings)
            elif v in ("n", "no"):
                settings["track_stats"] = False
                save_settings(settings)
        elif c == "4":
            key = input("  Which rule key to edit (or blank to cancel): ").strip()
            if key and key in settings["rules"]:
                raw = input(f"  New value for {key} (integer): ").strip()
                try:
                    settings["rules"][key] = int(raw)
                    save_settings(settings)
                except ValueError:
                    print("  Not an integer.")
            elif key:
                print("  Unknown key.")
        elif c == "5":
            confirm = input("  Reset all settings to defaults? (y/n): ").strip().lower()
            if confirm in ("y", "yes"):
                settings.clear()
                settings.update(json.loads(json.dumps(DEFAULT_SETTINGS)))
                save_settings(settings)
        elif c == "6":
            return


def main() -> None:
    stats = load_stats()
    settings = load_settings()
    save_settings(settings)
    print("Spades Simulator - you vs 3 AI (partner across).")
    while True:
        mode = "tracked" if settings["track_stats"] else "untracked"
        partner = settings.get("partner_style", "match")
        print(f"\n[difficulty={settings['difficulty']}, partner={partner}, {mode}]")
        print("(p)lay game, (s)tats, (o)ptions/settings, (q)uit?")
        c = input("> ").strip().lower()
        if c == "p":
            play_game(stats, settings)
        elif c == "s":
            print_stats(stats)
        elif c == "o":
            settings_menu(settings)
        elif c == "q":
            save_stats(stats)
            save_settings(settings)
            print("Bye.")
            return
        else:
            print("Enter p, s, o, or q.")


if __name__ == "__main__":
    main()
