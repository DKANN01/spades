# Spades Simulator

A terminal-based partnership Spades simulator for Python 3, built as a framework for testing bidding and play strategies against rule-based AI opponents.

You sit at the South seat with a partner (North) and play against two AI opponents (West, East). The game runs entirely in the terminal with ANSI-colored ASCII card art and a cross-shaped trick layout.

## Running

```bash
python3 spades.py
```

No dependencies — standard library only. Tested on Python 3.10+.

Type `quit` at any prompt to exit.

## Features

- **Full partnership Spades**: 13 cards each, bidding + 13 tricks per hand, target score (default 500).
- **Blind bidding**: bid without looking for 2× reward/penalty (available when trailing by 100+).
- **Must-break-spades** rule enforced.
- **Nil + Blind Nil**: ±100 / ±200.
- **Bag counter** per team with 10-bag penalty.
- **Stat tracking**: success rate on nil bids, blind bids, hands made, etc. Persisted to `~/spades/stats.json`.
- **Settings menu**: difficulty, partner AI style, stat tracking, house rules.

### Difficulty levels (opponents at seats W & E)
- **easy** — over-eager nils, noisy play, over-bags. Beatable with reasonable play.
- **medium** — EV-gated nil, moderate aggressiveness, light noise.
- **hard** — `adaptive-v7`: spades-online's bidder + score-adaptive EV nil overlay. Beats the base spades-online engine ~75% in 100-game matches.

### Partner styles (seat N, independent of difficulty)
- **match** — same strategy as the opponents' difficulty (default).
- **aggressive** — nils when hand looks safe; standard bidding.
- **conservative** — never nils; plays it safe.
- **ev** — nil only when model estimates P(success) ≥ 0.55.
- **strong** — `spades-online`, regardless of difficulty.

## AI strategy framework

Two selectable AI styles — this is the part meant to be extended:

### `aggressive` (default)
Custom trick estimator + play engine built here:
- `estimate_tricks(hand)` — bid estimator based on top cards, voids, spade length.
- `ai_bid(...)` — shades bids based on partner's prior bid, team cap at 13, suppresses nil after partner/opp nil, blind-bidding gated to the last bidder.
- `ai_play(...)` — branches for: your own nil (dump high under winner), partner nil cover, opponent nil defense, normal play with card memory.
- Card memory via `played_cards` tracked across tricks; `can_win_suit()` for guaranteed-winner leads.
- "Save the king" logic: when a higher card has already been played to the trick, play the minimum card that can still win, or the lowest if it can't.

### `spades-online`
Port of the SimpleBrain logic from online-spades.com, reverse-engineered from their JS bundle. Included as a baseline for comparison.

## Extending it

The pieces most useful for testing new strategies:

- **`ai_bid(hand, score_self, score_opp, difficulty, is_first_bidder, is_last_bidder, partner_bid, partner_blind, opp_bids, aggressiveness)`** — pure function returning `(bid, blind)`. Swap it with your own for a new bidding strategy.
- **`ai_play(pid, hand, trick, lead_suit, spades_broken, bids, blinds, tricks_won, played_cards)`** — pure function returning a `Card`. Swap it for a new playing strategy.
- **`estimate_tricks(hand)`** — scalar trick estimator; useful as a feature for anything else.
- **`can_win_suit(card, hand, played)`** — returns whether `card` is guaranteed to win if led, given what's been played.

All AI state (bids, blinds, tricks won, played cards) is already threaded through to the decision functions, so a new strategy can be dropped in without touching the game loop.

Longer-term: this scaffolding is intended for running matchups between different strategies (A vs. B across N hands) and tracking win/score deltas to evaluate bidding/play ideas quantitatively.

## Strategy matchups

### Pairwise tournament

```bash
python3 tournament.py --list
python3 tournament.py aggressive vs spades-online --games 50 --seed 1
python3 tournament.py aggressive vs basic --games 20 --trace-close 50
```

`--trace-close MARGIN` saves a JSON replay of each game decided by fewer than `MARGIN` points, under `traces/`. Replay it with:

```bash
python3 replay.py traces/game_017_margin40.json           # full detail
python3 replay.py traces/game_017_margin40.json --summary # just per-hand
python3 replay.py traces/game_017_margin40.json --hand 5  # just hand 5
```

### Parameter sweep (1-D)

```bash
python3 sweep.py --vary aggressiveness --values 0.0,0.3,0.6,1.0,1.5 \
    --opponent spades-online --games 50
```

Reports win rate per value with 95% Wilson CI bars.

### Parameter sweep (2-D heatmap)

```bash
python3 sweep2d.py \
    --x nil_danger_cap --x-values 1,2,3,4 \
    --y aggressiveness --y-values 0.3,0.6,1.0,1.5 \
    --opponent spades-online --games 20
```

Any key in `tunable.AGGRESSIVE_DEFAULTS` is a valid axis (nil_danger_cap, nil_mode, nil_ev_threshold, partner_shade_threshold, blind_prob_b100, etc.). Cells are colored by win rate.

### Decision diff between two strategies

```bash
python3 diff.py aggressive aggressive-ev --hands 50
python3 diff.py aggressive basic --hands 30 --show-plays
```

Replays the same hands under both strategies and reports where they bid or play differently — great for spotting what a change is actually doing.

### Round-robin + Bradley-Terry

```bash
python3 round_robin.py                  # all registered strategies
python3 round_robin.py --games 40 --only aggressive,spades-online,basic
```

Every pair plays `--games` games (seats swapped game-by-game to cancel seat luck). The full W/L matrix is fit by MLE under the Bradley-Terry model `P(i beats j) = π_i / (π_i + π_j)` via the Zermelo/MM iteration. Order-independent, no K-factor.

Output includes the fitted π strengths, a 400·log₁₀ rating centered at 1000 (chess-Elo-comparable scale), the raw H2H grid, and the model-predicted win-probability grid as a sanity check against actual results.

### Registered strategies (`strategies.py`)

- `aggressive` — baseline aggressive engine (legacy nil probabilities).
- `aggressive-ev` — same, but nil gated on an EV probability model (`tunable.nil_success_prob`).
- `aggressive-safe` — same, but never nils (aggressiveness=0).
- `spades-online` — ported SimpleBrain logic.
- `basic` — deterministic baseline.
- `random` — random legal play.

Add a one-off strategy by writing a `(bid_fn, play_fn)` pair over `BidContext` / `PlayContext` and calling `register("my-name")((bid_fn, play_fn))`.

Add a parameterized family by extending `tunable.AGGRESSIVE_DEFAULTS` and using `make_aggressive(**knobs)` (see `strategies.py` for examples). Any knob you add becomes sweepable by `sweep.py` / `sweep2d.py` automatically.

## Files

- `spades.py` — interactive game (UI, input, stat tracking).
- `strategies.py` — Strategy registry + `make_aggressive` factory.
- `tunable.py` — parameterized bidder + EV-based nil-success model.
- `engine.py` — headless `play_hand` / `play_game` (pure, seedable, optional trace capture).
- `tournament.py` — pairwise matchup CLI.
- `sweep.py` — 1-D parameter sweep.
- `sweep2d.py` — 2-D parameter sweep (ASCII heatmap).
- `round_robin.py` — all-pairs round-robin with Elo ranking.
- `diff.py` — decision-level diff between two strategies.
- `replay.py` — pretty-print a saved game trace.
- `~/spades/stats.json` — stat tracking (gitignored).
- `~/spades/settings.json` — user settings (gitignored).
- `traces/` — saved game replays (gitignored).

## Controls

- Number keys at prompts for bids and card selection.
- `quit` or `exit` at any prompt to leave.
