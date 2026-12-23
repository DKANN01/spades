"""Room state for multiplayer Spades.

A Room holds up to 4 seats plus the game config. Humans claim seats in
order; empty seats are filled with AIs when the host starts the game.
No persistence — rooms live in server memory for the single-process
Render instance. Rooms auto-expire after a period of inactivity so
abandoned rooms don't leak.
"""
from __future__ import annotations

import random
import string
import time
from dataclasses import dataclass, field
from typing import Optional

# Rooms expire if nothing happens in them for this long.
ROOM_IDLE_SECONDS = 2 * 60 * 60   # 2 hours
MAX_ROOMS = 50


@dataclass
class Seat:
    name: Optional[str] = None
    # Token proves ownership for subsequent API calls; given back to the
    # client at join time, never shown to anyone else.
    token: Optional[str] = None
    last_seen: float = 0.0

    @property
    def filled(self) -> bool:
        return self.name is not None


@dataclass
class Room:
    code: str
    seats: list[Seat] = field(default_factory=lambda: [Seat() for _ in range(4)])
    host_seat: int = 0
    difficulty: str = "hard"
    partner_style: str = "moderate"
    game_id: Optional[str] = None     # set when the host starts
    created_at: float = field(default_factory=time.time)
    last_activity: float = field(default_factory=time.time)

    def filled_seats(self) -> list[int]:
        return [i for i, s in enumerate(self.seats) if s.filled]

    def touch(self) -> None:
        self.last_activity = time.time()

    def public_view(self) -> dict:
        """Everything a client should know about the room (no tokens)."""
        return {
            "code": self.code,
            "seats": [
                {"seat": i, "name": s.name, "filled": s.filled}
                for i, s in enumerate(self.seats)
            ],
            "host_seat": self.host_seat,
            "difficulty": self.difficulty,
            "partner_style": self.partner_style,
            "game_id": self.game_id,
            "started": self.game_id is not None,
        }


# ---------- Registry ----------

_ROOMS: dict[str, Room] = {}
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # omit 0/O/1/I for clarity


def _gen_code() -> str:
    for _ in range(100):
        c = "".join(random.choice(_CODE_ALPHABET) for _ in range(4))
        if c not in _ROOMS:
            return c
    raise RuntimeError("couldn't allocate room code")


def _prune() -> None:
    now = time.time()
    stale = [c for c, r in _ROOMS.items() if now - r.last_activity > ROOM_IDLE_SECONDS]
    for c in stale:
        _ROOMS.pop(c, None)


def create_room(difficulty: str, partner_style: str, host_name: str) -> tuple[Room, str]:
    """Create a room with the host already seated at seat 0.
    Returns (room, host_token)."""
    _prune()
    if len(_ROOMS) >= MAX_ROOMS:
        raise ValueError("server is full; try again later")
    code = _gen_code()
    room = Room(code=code, difficulty=difficulty, partner_style=partner_style)
    token = _mint_token()
    room.seats[0] = Seat(name=host_name, token=token, last_seen=time.time())
    room.host_seat = 0
    _ROOMS[code] = room
    return room, token


def join_room(code: str, name: str) -> tuple[Room, int, str]:
    """Claim the first open seat. Returns (room, seat_index, token).
    If `name` matches a seat that's already in the room (reconnect),
    hands back the existing seat with a new token."""
    _prune()
    room = _ROOMS.get(code.upper())
    if room is None:
        raise ValueError("room not found")
    # Reconnect path: same name → same seat.
    for i, s in enumerate(room.seats):
        if s.filled and s.name == name:
            s.token = _mint_token()
            s.last_seen = time.time()
            room.touch()
            return room, i, s.token
    # Fresh join: first empty seat.
    for i, s in enumerate(room.seats):
        if not s.filled:
            token = _mint_token()
            room.seats[i] = Seat(name=name, token=token, last_seen=time.time())
            room.touch()
            return room, i, token
    raise ValueError("room is full")


def get_room(code: str) -> Room:
    r = _ROOMS.get(code.upper())
    if r is None:
        raise ValueError("room not found")
    return r


def verify_seat(code: str, seat: int, token: str) -> Room:
    """Return the room if (seat, token) matches; otherwise raise."""
    r = get_room(code)
    if seat < 0 or seat >= 4:
        raise ValueError("bad seat")
    if r.seats[seat].token != token or token is None:
        raise ValueError("bad token")
    r.seats[seat].last_seen = time.time()
    r.touch()
    return r


def _mint_token() -> str:
    return "".join(random.choice(string.ascii_letters + string.digits) for _ in range(24))
