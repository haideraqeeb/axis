import codecs
import secrets
from dataclasses import dataclass, field
from io import StringIO
from pathlib import PureWindowsPath

import webvtt
from webvtt.errors import WebVTTError

MAX_SUBTITLE_SIZE = 512 * 1024
MAX_TRACKS = 8


@dataclass(frozen=True)
class SubtitleTrack:
    id: str
    label: str
    content: bytes

    @classmethod
    def parse(cls, filename: str, data: bytes) -> "SubtitleTrack":
        path = PureWindowsPath(filename)
        extension = path.suffix.lower()
        if extension not in (".srt", ".vtt"):
            raise ValueError("Choose an SRT or WebVTT subtitle file.")
        if len(data) > MAX_SUBTITLE_SIZE:
            raise ValueError("Choose a subtitle file of 512 KiB or less.")
        is_vtt = extension == ".vtt"
        utf16 = not is_vtt and data.startswith((codecs.BOM_UTF16_BE, codecs.BOM_UTF16_LE))
        try:
            text = data.decode("utf-16" if utf16 else "utf-8-sig")
            parsed = webvtt.from_buffer(
                StringIO(text, newline=None), format="vtt" if is_vtt else "srt", strict=is_vtt,
            )
            if not parsed.captions or not all(
                cue.start_in_milliseconds < cue.end_in_milliseconds for cue in parsed.captions
            ):
                raise ValueError("No valid subtitle timeline")
        except (WebVTTError, ValueError):
            raise ValueError("This subtitle file has invalid text or cue timings.") from None
        # Keep WebVTT cue settings and header information intact.
        content = (text if is_vtt else parsed.content).encode("utf-8")
        if len(content) > MAX_SUBTITLE_SIZE:
            raise ValueError("The converted subtitle track exceeds 512 KiB.")
        label = "".join(char for char in path.stem if char.isprintable()).strip()[:60]
        return cls(secrets.token_hex(16), label or "Subtitles", content)


@dataclass
class SubtitleTracks:
    tracks: dict[str, SubtitleTrack] = field(default_factory=dict)
    selected: str | None = None
    revision: int = 0

    def add(self, track: SubtitleTrack) -> None:
        if track.id not in self.tracks:
            if len(self.tracks) >= MAX_TRACKS:
                raise ValueError(f"This room already has {MAX_TRACKS} subtitle tracks.")
            self.tracks[track.id] = track
        self.select(track.id)

    def select(self, track_id: str | None) -> None:
        if track_id is not None and track_id not in self.tracks:
            raise ValueError("Choose a subtitle track from this room.")
        if self.selected != track_id:
            self.selected = track_id
            self.revision += 1

    def snapshot(self) -> dict:
        return {
            "revision": self.revision,
            "selected": self.selected,
            "tracks": [{"id": track.id, "label": track.label} for track in self.tracks.values()],
        }
