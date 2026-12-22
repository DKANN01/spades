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
- **Settings menu**: difficulty, stat tracking, AI style, AI aggressiveness, house rules (scoring tunables).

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

### Parameter sweep

```bash
python3 sweep.py --vary aggressiveness --values 0.0,0.3,0.6,1.0,1.5 \
    --opponent spades-online --games 50
```

Reports win rate per value with 95% Wilson CI bars. Extend `sweep.py` to add more knobs as new tunables are introduced in `make_aggressive(...)`.

### Round-robin + Elo

```bash
python3 round_robin.py                  # all registered strategies
python3 round_robin.py --games 40 --only aggressive,spades-online,basic
```

Every pair plays `--games` games, seats swapped game-by-game. Reports an Elo table (K=32, start 1000) and a head-to-head grid.

### Registered strategies (`strategies.py`)

- `aggressive` — the main engine described above.
- `spades-online` — ported SimpleBrain logic.
- `basic` — deterministic baseline (bid `estimate_tricks`, play lowest legal / minimum-beating).
- `random` — random legal play.

Add a new one by writing a `(bid_fn, play_fn)` pair over `BidContext` / `PlayContext` and calling `register("my-name")((bid_fn, play_fn))`. Or, for parameterized families, write a `make_*` factory returning a `Strategy` (see `make_aggressive`).

## Files

- `spades.py` — interactive game (UI, input, stat tracking).
- `strategies.py` — Strategy registry + `make_aggressive` factory.
- `engine.py` — headless `play_hand` / `play_game` (pure, seedable, optional trace capture).
- `tournament.py` — pairwise matchup CLI.
- `sweep.py` — parameter sweep over a tunable knob.
- `round_robin.py` — all-pairs round-robin with Elo ranking.
- `replay.py` — pretty-print a saved game trace.
- `~/spades/stats.json` — stat tracking (gitignored).
- `~/spades/settings.json` — user settings (gitignored).
- `traces/` — saved game replays (gitignored).

## Controls

- Number keys at prompts for bids and card selection.
- `quit` or `exit` at any prompt to leave.
