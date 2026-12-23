"""FastAPI server for the web Spades client.

Single-player v1: one WebGame per browser session, held in memory.
Run:  uvicorn web.server:app --reload --port 8000
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from web.game import WebGame


app = FastAPI(title="Spades")

WEB_DIR = Path(__file__).parent
STATIC_DIR = WEB_DIR / "static"

GAMES: dict[str, WebGame] = {}


class NewGameReq(BaseModel):
    difficulty: str = "hard"
    partner_style: str = "moderate"


class BidReq(BaseModel):
    bid: int
    blind: bool = False


class PlayReq(BaseModel):
    card: str


def _get(game_id: str) -> WebGame:
    g = GAMES.get(game_id)
    if g is None:
        raise HTTPException(status_code=404, detail="game not found")
    return g


@app.post("/api/new")
def new_game(req: NewGameReq) -> dict:
    g = WebGame(difficulty=req.difficulty, partner_style=req.partner_style)
    GAMES[g.game_id] = g
    return g.to_dict()


@app.get("/api/state/{game_id}")
def get_state(game_id: str) -> dict:
    return _get(game_id).to_dict()


@app.post("/api/bid/{game_id}")
def post_bid(game_id: str, req: BidReq) -> dict:
    g = _get(game_id)
    try:
        g.apply_bid(req.bid, req.blind)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return g.to_dict()


@app.post("/api/play/{game_id}")
def post_play(game_id: str, req: PlayReq) -> dict:
    g = _get(game_id)
    try:
        g.apply_play(req.card)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return g.to_dict()


@app.post("/api/next_trick/{game_id}")
def next_trick(game_id: str) -> dict:
    g = _get(game_id)
    try:
        g.next_trick()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return g.to_dict()


@app.post("/api/next_hand/{game_id}")
def next_hand(game_id: str) -> dict:
    g = _get(game_id)
    try:
        g.next_hand()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return g.to_dict()


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
