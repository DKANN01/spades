"""Fixed dev/test seed split for evaluating strategies.

DEV_SEEDS: tune and iterate here, as much as you want.
TEST_SEEDS: held-out. Only look at these when gating a shipping decision.
            Do NOT use these to pick knob values or "fix" a regression.

Each seed is passed to engine.play_game(seed=...) so the whole game
(deal order + any internal RNG) is reproducible.
"""
from __future__ import annotations

DEV_SEEDS: list[int] = list(range(1000, 1500))   # 500 seeds
TEST_SEEDS: list[int] = list(range(50_000, 50_500))  # 500 seeds, far from DEV


def dev(n: int | None = None) -> list[int]:
    return DEV_SEEDS if n is None else DEV_SEEDS[:n]


def test(n: int | None = None) -> list[int]:
    return TEST_SEEDS if n is None else TEST_SEEDS[:n]
