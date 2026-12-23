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
from web import room as rooms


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


class CreateRoomReq(BaseModel):
    name: str
    difficulty: str = "hard"
    partner_style: str = "moderate"


class JoinRoomReq(BaseModel):
    name: str


class StartRoomReq(BaseModel):
    seat: int
    token: str


class RoomBidReq(BaseModel):
    seat: int
    token: str
    bid: int
    blind: bool = False


class RoomPlayReq(BaseModel):
    seat: int
    token: str
    card: str


class RoomActReq(BaseModel):
    seat: int
    token: str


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
        g.apply_bid(0, req.bid, req.blind)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return g.to_dict()


@app.post("/api/play/{game_id}")
def post_play(game_id: str, req: PlayReq) -> dict:
    g = _get(game_id)
    try:
        g.apply_play(0, req.card)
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


# ---------- Multiplayer rooms ----------

def _strip_name(raw: str) -> str:
    name = (raw or "").strip()[:20]
    if not name:
        raise HTTPException(status_code=400, detail="name required")
    return name


@app.post("/api/room/create")
def room_create(req: CreateRoomReq) -> dict:
    name = _strip_name(req.name)
    try:
        room, token = rooms.create_room(req.difficulty, req.partner_style, name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    view = room.public_view()
    view["you"] = {"seat": 0, "token": token}
    return view


@app.post("/api/room/{code}/join")
def room_join(code: str, req: JoinRoomReq) -> dict:
    name = _strip_name(req.name)
    try:
        room, seat, token = rooms.join_room(code, name)
    except ValueError as e:
        raise HTTPException(status_code=404 if "not found" in str(e) else 400, detail=str(e))
    view = room.public_view()
    view["you"] = {"seat": seat, "token": token}
    return view


@app.get("/api/room/{code}")
def room_state(code: str) -> dict:
    try:
        r = rooms.get_room(code)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return r.public_view()


@app.post("/api/room/{code}/start")
def room_start(code: str, req: StartRoomReq) -> dict:
    try:
        room = rooms.verify_seat(code, req.seat, req.token)
    except ValueError as e:
        raise HTTPException(status_code=403, detail=str(e))
    if req.seat != room.host_seat:
        raise HTTPException(status_code=403, detail="only the host can start")
    if room.game_id is not None:
        raise HTTPException(status_code=400, detail="game already started")
    human_seats = {i for i, s in enumerate(room.seats) if s.filled}
    g = WebGame(
        difficulty=room.difficulty,
        partner_style=room.partner_style,
        human_seats=human_seats,
    )
    GAMES[g.game_id] = g
    room.game_id = g.game_id
    room.touch()
    return room.public_view()


# ---------- In-game room actions (routed by seat + token) ----------

def _room_player_names(room: rooms.Room) -> list[str]:
    return [
        (s.name if s.filled else "AI")
        for s in room.seats
    ]


def _room_game(code: str, seat: int, token: str) -> tuple[rooms.Room, WebGame]:
    try:
        room = rooms.verify_seat(code, seat, token)
    except ValueError as e:
        raise HTTPException(status_code=403, detail=str(e))
    if room.game_id is None:
        raise HTTPException(status_code=400, detail="game not started yet")
    g = GAMES.get(room.game_id)
    if g is None:
        raise HTTPException(status_code=404, detail="game expired")
    return room, g


@app.get("/api/room/{code}/state")
def room_game_state(code: str, seat: int, token: str) -> dict:
    room, g = _room_game(code, seat, token)
    return {
        **g.to_dict(seat=seat, player_names=_room_player_names(room)),
        "room": room.public_view(),
    }


@app.post("/api/room/{code}/bid")
def room_bid(code: str, req: RoomBidReq) -> dict:
    room, g = _room_game(code, req.seat, req.token)
    try:
        g.apply_bid(req.seat, req.bid, req.blind)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {
        **g.to_dict(seat=req.seat, player_names=_room_player_names(room)),
        "room": room.public_view(),
    }


@app.post("/api/room/{code}/play")
def room_play(code: str, req: RoomPlayReq) -> dict:
    room, g = _room_game(code, req.seat, req.token)
    try:
        g.apply_play(req.seat, req.card)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {
        **g.to_dict(seat=req.seat, player_names=_room_player_names(room)),
        "room": room.public_view(),
    }


@app.post("/api/room/{code}/next_trick")
def room_next_trick(code: str, req: RoomActReq) -> dict:
    room, g = _room_game(code, req.seat, req.token)
    g.next_trick()
    return {
        **g.to_dict(seat=req.seat, player_names=_room_player_names(room)),
        "room": room.public_view(),
    }


@app.post("/api/room/{code}/next_hand")
def room_next_hand(code: str, req: RoomActReq) -> dict:
    room, g = _room_game(code, req.seat, req.token)
    g.next_hand()
    return {
        **g.to_dict(seat=req.seat, player_names=_room_player_names(room)),
        "room": room.public_view(),
    }


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
