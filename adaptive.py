"""Adaptive strategy experiments.

The key weakness of spades-online (self-match): it averages 9.4 overtricks
per team per game (≈1 bag per hand), i.e. it under-bids by ~1 trick on
hands it could claim. These variants attempt to convert bags → contract
points by bidding more aggressively when the hand merits it.

Variants:
  adaptive-v1  spades-online base + "+1 on high-trump hands"
  adaptive-v2  v1 + opportunistic nil via EV model (threshold 0.75)
  adaptive-v3  v2 + score-adaptive (bid shadier when ahead ≥ 150)
"""
from __future__ import annotations

from typing import Optional

from spades import Card, RANK_VAL, spades_online_bid, ai_play
from strategies import Strategy, BidContext, PlayContext, REGISTRY, _aggressive_play
from tunable import nil_success_prob


def _trick_boost(hand: list[Card]) -> int:
    """How many tricks over what spades-online typically bids this hand is worth.

    Signals: long spades, multiple aces, A+K combos. Returns 0, 1, or 2.
    """
    spades = [c for c in hand if c.suit == "S"]
    n_sp = len(spades)
    high_sp = sum(1 for c in spades if c.val >= RANK_VAL["Q"])
    aces = sum(1 for c in hand if c.rank == "A")
    ak_pairs = 0
    for s in ("C", "D", "H"):
        suit_ranks = {c.rank for c in hand if c.suit == s}
        if "A" in suit_ranks and "K" in suit_ranks:
            ak_pairs += 1

    score = 0
    # Long trump length is under-rewarded by the base bidder.
    if n_sp >= 6:
        score += 2
    elif n_sp == 5:
        score += 1
    # Multiple high spades.
    if high_sp >= 2 and n_sp >= 4:
        score += 1
    # Aces and A-K combos.
    if aces >= 3:
        score += 1
    if ak_pairs >= 1 and aces >= 2:
        score += 1

    return min(2, score)


def adaptive_v1_bid(ctx: BidContext) -> tuple[int, bool]:
    base_bid, blind = spades_online_bid(
        ctx.hand, ctx.team_score, ctx.opp_score, "hard", ctx.partner_bid
    )
    if blind or base_bid == 0:
        return (base_bid, blind)
    boost = _trick_boost(ctx.hand)
    new_bid = base_bid + boost
    # Respect team cap.
    if ctx.partner_bid is not None and ctx.partner_bid > 0:
        new_bid = min(new_bid, 13 - ctx.partner_bid)
    return (max(1, new_bid), False)


def adaptive_v2_bid(ctx: BidContext) -> tuple[int, bool]:
    # Opportunistic nil first.
    opp_nilled = any(b == 0 for b in ctx.opp_bids)
    partner_nilled = ctx.partner_bid == 0
    if not partner_nilled and not opp_nilled:
        behind = ctx.opp_score - ctx.team_score
        if behind < 200:  # don't nil if we're already losing badly
            p = nil_success_prob(ctx.hand)
            if p >= 0.75:
                return (0, False)
    return adaptive_v1_bid(ctx)


def adaptive_v3_bid(ctx: BidContext) -> tuple[int, bool]:
    ahead = ctx.team_score - ctx.opp_score
    bid, blind = adaptive_v2_bid(ctx)
    # When sitting on a big lead, stop bidding into bag penalties.
    if ahead >= 150 and bid >= 4 and not blind:
        bid = bid - 1
    return (bid, blind)


# -------------------- v4: surgical --------------------
# Hypothesis: spades-online only under-bids on the strongest hands, but my v1
# was boosting middling hands too. Boost only when base bid is low AND the
# hand carries real trick-taking power.

def _conservative_trick_count(hand: list[Card]) -> int:
    """Count tricks we're *very* confident about. Used to decide when to add 1."""
    n = 0
    # Aces in suits of length <= 4 are basically tricks.
    for s in ("C", "D", "H"):
        off = [c for c in hand if c.suit == s]
        if any(c.rank == "A" for c in off) and len(off) <= 4:
            n += 1
    # Trump count beyond 3.
    spades = [c for c in hand if c.suit == "S"]
    n += max(0, len(spades) - 3)
    # High spades.
    for c in spades:
        if c.rank in ("A", "K"):
            n += 1
    return n


def adaptive_v4_bid(ctx: BidContext) -> tuple[int, bool]:
    # Opportunistic nil first.
    opp_nilled = any(b == 0 for b in ctx.opp_bids)
    partner_nilled = ctx.partner_bid == 0
    if not partner_nilled and not opp_nilled:
        behind = ctx.opp_score - ctx.team_score
        if behind < 200:
            p = nil_success_prob(ctx.hand)
            if p >= 0.80:
                return (0, False)

    base_bid, blind = spades_online_bid(
        ctx.hand, ctx.team_score, ctx.opp_score, "hard", ctx.partner_bid
    )
    if blind or base_bid == 0:
        return (base_bid, blind)

    conf = _conservative_trick_count(ctx.hand)
    # Only boost when base is low-ish AND the hand has clear extra tricks.
    if base_bid <= 3 and conf >= base_bid + 2:
        base_bid += 1
    elif base_bid <= 4 and conf >= base_bid + 3:
        base_bid += 1

    # Defensive: shade down when way ahead.
    ahead = ctx.team_score - ctx.opp_score
    if ahead >= 150 and base_bid >= 4:
        base_bid -= 1

    if ctx.partner_bid is not None and ctx.partner_bid > 0:
        base_bid = min(base_bid, 13 - ctx.partner_bid)
    return (max(1, base_bid), False)


# -------------------- v5: bag-aware --------------------
# When our team has 7+ bags accumulated (one more bag triggers the -100
# penalty), play through contracts accurately -- i.e. bid the ceiling, not
# the floor, of our trick estimate.

def adaptive_v5_bid(ctx: BidContext) -> tuple[int, bool]:
    bid, blind = adaptive_v4_bid(ctx)
    # bag awareness needs a per-team-bag signal, not yet threaded through BidContext;
    # for now treat as same as v4. Wire-up happens in engine if we add it.
    return (bid, blind)


REGISTRY["adaptive-v1"] = Strategy(name="adaptive-v1", bid=adaptive_v1_bid, play=_aggressive_play)
REGISTRY["adaptive-v2"] = Strategy(name="adaptive-v2", bid=adaptive_v2_bid, play=_aggressive_play)
REGISTRY["adaptive-v3"] = Strategy(name="adaptive-v3", bid=adaptive_v3_bid, play=_aggressive_play)
REGISTRY["adaptive-v4"] = Strategy(name="adaptive-v4", bid=adaptive_v4_bid, play=_aggressive_play)


# -------------------- v6: minimal, just the EV-nil overlay --------------------
# Clean ablation of v4: spades-online bid + EV-threshold nil, no boost, no
# defensive shade. If this matches v4, the boost/shade were noise.

def adaptive_v6_bid(ctx: BidContext) -> tuple[int, bool]:
    opp_nilled = any(b == 0 for b in ctx.opp_bids)
    partner_nilled = ctx.partner_bid == 0
    if not partner_nilled and not opp_nilled:
        behind = ctx.opp_score - ctx.team_score
        if behind < 200:
            if nil_success_prob(ctx.hand) >= 0.80:
                return (0, False)
    return spades_online_bid(
        ctx.hand, ctx.team_score, ctx.opp_score, "hard", ctx.partner_bid
    )


REGISTRY["adaptive-v6"] = Strategy(name="adaptive-v6", bid=adaptive_v6_bid, play=_aggressive_play)


# -------------------- v7: score-adaptive nil threshold --------------------
# When behind: take more nil risk (lower threshold).
# When ahead: refuse marginal nils (raise threshold).
# Linear curve: threshold = clamp(center - slope*delta/100, lo, hi)

def make_adaptive_v7(
    center: float = 0.78,
    slope: float = 0.06,
    lo: float = 0.60,
    hi: float = 0.92,
) -> "Strategy":
    def bid_fn(ctx: BidContext) -> tuple[int, bool]:
        opp_nilled = any(b == 0 for b in ctx.opp_bids)
        partner_nilled = ctx.partner_bid == 0
        if not partner_nilled and not opp_nilled:
            delta = ctx.team_score - ctx.opp_score
            threshold = max(lo, min(hi, center + slope * delta / 100.0))
            if nil_success_prob(ctx.hand) >= threshold:
                return (0, False)
        return spades_online_bid(
            ctx.hand, ctx.team_score, ctx.opp_score, "hard", ctx.partner_bid
        )
    name = f"adaptive-v7[c={center},s={slope}]"
    return Strategy(name=name, bid=bid_fn, play=_aggressive_play)


def adaptive_v7_bid(ctx: BidContext) -> tuple[int, bool]:
    """Legacy direct call -- same as make_adaptive_v7() defaults."""
    return make_adaptive_v7().bid(ctx)


# -------------------- v8: bag-aware --------------------
# When team is 1-2 bags from the penalty, don't bid deliberately low to
# avoid bags (overtricks bags) and avoid risky nils.

def adaptive_v8_bid(ctx: BidContext) -> tuple[int, bool]:
    bag_pen_thresh = ctx.rules.get("bag_penalty_threshold", 10)
    bags_to_penalty = bag_pen_thresh - ctx.team_bags
    near_bag_cliff = bags_to_penalty <= 2  # 1-2 overtricks triggers -100

    opp_nilled = any(b == 0 for b in ctx.opp_bids)
    partner_nilled = ctx.partner_bid == 0

    if not partner_nilled and not opp_nilled:
        delta = ctx.team_score - ctx.opp_score
        if delta >= 150:
            threshold = 0.90
        elif delta >= 50:
            threshold = 0.82
        elif delta >= -50:
            threshold = 0.78
        elif delta >= -150:
            threshold = 0.70
        else:
            threshold = 0.60
        # Cliff: avoid nil here because failed nil = +contract tricks for opp
        # = more bags for them, not us; but a successful nil doesn't help
        # the bag situation and makes it no worse. Keep nil enabled but strict.
        if near_bag_cliff:
            threshold = min(1.0, threshold + 0.08)
        if nil_success_prob(ctx.hand) >= threshold:
            return (0, False)

    bid, blind = spades_online_bid(
        ctx.hand, ctx.team_score, ctx.opp_score, "hard", ctx.partner_bid
    )
    # Cliff: bid the hand accurately (don't underbid) so overtricks go to
    # made contracts instead of becoming bags.
    if near_bag_cliff and not blind and bid > 0:
        conf = _conservative_trick_count(ctx.hand)
        if conf > bid:
            bid = min(bid + 1, 13 - (ctx.partner_bid or 0) if ctx.partner_bid and ctx.partner_bid > 0 else bid + 1)
    return (bid, blind)


REGISTRY["adaptive-v7"] = Strategy(name="adaptive-v7", bid=adaptive_v7_bid, play=_aggressive_play)
REGISTRY["adaptive-v8"] = Strategy(name="adaptive-v8", bid=adaptive_v8_bid, play=_aggressive_play)


# -------------------- v10: stateful opponent observation --------------------
# Tracks opp-team bagging / nilling / contract-setting rate within the game
# and tightens or loosens our bidding in response.

class _ObsState:
    def __init__(self):
        self.hands_seen = 0
        self.opp_bags_accumulated = 0
        self.opp_nils_attempted = 0
        self.opp_nils_made = 0
        self.opp_contracts_set = 0
        self.opp_contracts_total = 0
        self.my_team = None  # 0 or 1, learned from on_game_start context? no; from bid ctx


def make_adaptive_v10() -> Strategy:
    state = _ObsState()

    def on_game_start(seat_names: list[str]) -> None:
        state.__init__()

    def on_hand_end(hr: dict) -> None:
        state.hands_seen += 1
        # Figure out my team from bid context cache (set on first bid).
        if state.my_team is None:
            return
        opp_team = 1 - state.my_team
        state.opp_bags_accumulated = hr["team_bags_after"][opp_team]
        # Nils + contracts for opp team.
        for p in range(4):
            if (p % 2) == opp_team:
                if hr["bids"][p] == 0:
                    state.opp_nils_attempted += 1
                    if hr["tricks_won"][p] == 0:
                        state.opp_nils_made += 1
        opp_members = [p for p in range(4) if (p % 2) == opp_team]
        cb = sum(hr["bids"][p] for p in opp_members if hr["bids"][p] > 0)
        ct = sum(hr["tricks_won"][p] for p in opp_members if hr["bids"][p] > 0)
        if cb > 0:
            state.opp_contracts_total += 1
            if ct < cb:
                state.opp_contracts_set += 1

    def bid_fn(ctx: BidContext) -> tuple[int, bool]:
        # Cache my team on first call.
        if state.my_team is None:
            state.my_team = ctx.player_idx % 2

        opp_nilled = any(b == 0 for b in ctx.opp_bids)
        partner_nilled = ctx.partner_bid == 0

        # Nil threshold curve, with observation-based shade:
        #  - If opps are near bag penalty, they'll self-destruct; safer to
        #    protect our baseline by raising nil threshold.
        #  - If opp nil rate is high so far, we expect them to keep trying;
        #    no direct effect on our bid, but could later be used in play.
        if not partner_nilled and not opp_nilled:
            delta = ctx.team_score - ctx.opp_score
            threshold = max(0.60, min(0.92, 0.78 + 0.06 * delta / 100.0))
            # If opps are 2 bags from the penalty, don't bet the hand; let
            # them hang themselves.
            bag_pen = ctx.rules.get("bag_penalty_threshold", 10)
            opp_bags_to_cliff = bag_pen - ctx.opp_bags
            if opp_bags_to_cliff <= 2:
                threshold = min(1.0, threshold + 0.05)
            if nil_success_prob(ctx.hand) >= threshold:
                return (0, False)

        return spades_online_bid(
            ctx.hand, ctx.team_score, ctx.opp_score, "hard", ctx.partner_bid
        )

    return Strategy(
        name="adaptive-v10",
        bid=bid_fn,
        play=_aggressive_play,
        on_game_start=on_game_start,
        on_hand_end=on_hand_end,
    )


REGISTRY["adaptive-v10"] = make_adaptive_v10()


# -------------------- v11: v7 bidding + legacy "voids" (placeholder) --------------------

def _v11_make():
    from smart_play import smart_play
    return Strategy(name="adaptive-v11", bid=adaptive_v7_bid, play=smart_play)


REGISTRY["adaptive-v11"] = _v11_make()


# -------------------- v12: v7 bid + smart_play (per-trick aware) + stateful hooks --------------------

def make_adaptive_v12() -> Strategy:
    """Full bundle: v7's score-adaptive bid, v10's observation hooks, and
    smart_play (which uses PlayContext.past_tricks for void inference)."""
    from smart_play import smart_play
    state = _ObsState()

    def on_game_start(seat_names):
        state.__init__()

    def on_hand_end(hr):
        state.hands_seen += 1

    def bid_fn(ctx: BidContext):
        return make_adaptive_v7().bid(ctx)

    return Strategy(
        name="adaptive-v12",
        bid=bid_fn,
        play=smart_play,
        on_game_start=on_game_start,
        on_hand_end=on_hand_end,
    )


REGISTRY["adaptive-v12"] = make_adaptive_v12()


# -------------------- v13: hard-mode default --------------------
# v7's proven bid + proven ai_play + stateful hooks that observe opp patterns
# across hands within a game. The hooks are harmless vs rule-based opponents
# but provide hand-count / score-trajectory context that human-adaptive logic
# can later use.

def make_adaptive_v13() -> Strategy:
    state = _ObsState()

    def on_game_start(seat_names):
        state.__init__()

    def on_hand_end(hr):
        state.hands_seen += 1
        # Opp-team bag accumulation (for future bag-cliff play-side logic).
        # Team-of-me is inferred lazily on first bid.
        if state.my_team is not None:
            state.opp_bags_accumulated = hr["team_bags_after"][1 - state.my_team]

    def bid_fn(ctx: BidContext):
        if state.my_team is None:
            state.my_team = ctx.player_idx % 2
        return make_adaptive_v7().bid(ctx)

    return Strategy(
        name="adaptive-v13",
        bid=bid_fn,
        play=_aggressive_play,
        on_game_start=on_game_start,
        on_hand_end=on_hand_end,
    )


REGISTRY["adaptive-v13"] = make_adaptive_v13()


# -------------------- v11 ablations: surgical smart_play fixes --------------------
# v11a: fix void-aware guaranteed_winner only.
# v11b: fix partner_nil_high only.
# v11ab: both.

def _v11_variant(name: str, fix_guaranteed: bool, fix_partner_nil: bool) -> Strategy:
    from smart_play import make_smart_play
    return Strategy(
        name=name,
        bid=adaptive_v7_bid,
        play=make_smart_play(
            fix_guaranteed=fix_guaranteed,
            fix_partner_nil=fix_partner_nil,
        ),
    )


REGISTRY["adaptive-v11a"] = _v11_variant("adaptive-v11a", True, False)
REGISTRY["adaptive-v11b"] = _v11_variant("adaptive-v11b", False, True)
REGISTRY["adaptive-v11ab"] = _v11_variant("adaptive-v11ab", True, True)
