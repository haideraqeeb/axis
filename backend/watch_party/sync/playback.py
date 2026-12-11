import math
import re
from dataclasses import dataclass
from typing import Literal


def finite_seconds(value: object) -> float:
    if type(value) not in (int, float):
        raise ValueError("Expected a finite playback time in seconds.")
    try:
        seconds = float(value)
    except OverflowError:
        raise ValueError("Expected a finite playback time in seconds.") from None
    if not math.isfinite(seconds):
        raise ValueError("Expected a finite playback time in seconds.")
    return seconds


@dataclass(frozen=True)
class PlaybackCommand:
    action: Literal["play", "pause", "seek", "subtitle"]
    position: float = 0.0
    track_id: str | None = None

    @classmethod
    def from_input(cls, value: object) -> "PlaybackCommand":
        if isinstance(value, dict):
            action = value.get("action")
            if action in ("play", "pause"):
                return cls(action)
            if action == "seek":
                return cls("seek", finite_seconds(value.get("position")))
            if action == "subtitle" and "track_id" in value:
                track_id = value["track_id"]
                if track_id is None or isinstance(track_id, str) and re.fullmatch(r"[0-9a-f]{32}", track_id):
                    return cls("subtitle", track_id=track_id)
        raise ValueError("Send a play, pause, seek, or subtitle command.")


@dataclass
class Playback:
    duration: float
    anchor_time: float
    position: float = 0.0
    playing: bool = False
    revision: int = 0

    def _sample(self, now: float) -> float:
        if not self.playing:
            return self.position
        position = self.position + (now - self.anchor_time)
        if position < self.duration:
            return position
        self._set(self.duration, False, now)
        return self.duration

    def _set(self, position: float, playing: bool, now: float) -> None:
        self.position = position
        self.playing = playing
        self.anchor_time = now
        self.revision += 1

    def snapshot(self, now: float, command: PlaybackCommand | None = None) -> dict:
        position = self._sample(now)
        if command is not None:
            if command.action == "seek":
                position = min(self.duration, max(0.0, command.position))
                self._set(position, self.playing and position < self.duration, now)
            elif command.action == "play" and not self.playing:
                if position >= self.duration:
                    position = 0.0
                self._set(position, True, now)
            elif command.action == "pause" and self.playing:
                self._set(position, False, now)
        return {
            "revision": self.revision,
            "position": position,
            "playing": self.playing,
            "sampled_at": now,
        }
