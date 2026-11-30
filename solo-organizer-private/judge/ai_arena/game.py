from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

ADAPTER_VERSION = 1


@dataclass(frozen=True)
class GameSpec:
    id: str
    version: str
    maps: tuple[str, ...]
    player_counts: tuple[int, ...]
    max_steps: int
    adapter_version: int = ADAPTER_VERSION

    def __post_init__(self):
        if not self.id or not self.version or not self.maps or not self.player_counts:
            raise ValueError("game ID, rules version, maps and seat counts are required")
        if type(self.max_steps) is not int or self.max_steps < 1:
            raise ValueError("maximum steps must be a positive integer")
        if any(type(count) is not int or count < 1 for count in self.player_counts):
            raise ValueError("seat counts must be positive integers")
        if len(set(self.maps)) != len(self.maps) or any(not name for name in self.maps):
            raise ValueError("map IDs must be nonempty and unique")


class InvalidAction(ValueError):
    """A well-formed message contains an illegal game action."""


class Game(Protocol):
    def game_info(self, seat: int) -> Any: ...
    def active_seats(self) -> tuple[int, ...]: ...
    def observe(self, seat: int) -> Any: ...
    def validate_action(self, seat: int, action: Any) -> Any: ...
    def fallback(self, seat: int) -> Any: ...
    def step(self, actions: dict[int, Any]) -> list[dict]: ...
    def snapshot(self) -> Any: ...
    def finished(self) -> bool: ...
    def scores(self) -> list[int | float]: ...
