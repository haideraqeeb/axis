import re
import secrets
from dataclasses import dataclass, field
from ipaddress import ip_address, ip_network
from threading import Lock
from time import monotonic
from typing import Callable

from ..media.shared import SharedVideo
from ..subtitles.tracks import SubtitleTrack, SubtitleTracks
from ..sync.playback import Playback, PlaybackCommand, finite_seconds
from ..torrents.source import TorrentVideo

TAILSCALE_V4 = ip_network("100.64.0.0/10")
TAILSCALE_V6 = ip_network("fd7a:115c:a1e0::/48")
INVITE_TOKEN = re.compile(r"[A-Za-z0-9_-]{32}")
RECONNECT_TOKEN = re.compile(r"[0-9a-f]{64}")
ROOM_ID = re.compile(r"[A-Za-z0-9_-]{22}")
FILE_DIGEST = re.compile(r"[0-9a-f]{64}")


class RoomError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def invite_parts(code: object) -> tuple[str, str]:
    if isinstance(code, str) and len(code) <= 128 and code.startswith("wp1."):
        address, _, token = code[4:].rpartition(".")
        if INVITE_TOKEN.fullmatch(token) and "%" not in address:
            try:
                ip = ip_address(address)
            except ValueError:
                pass
            else:
                if ip in TAILSCALE_V4 or ip in TAILSCALE_V6:
                    return str(ip), token
    raise RoomError(400, "Enter a valid Watch Party invite.")


@dataclass(frozen=True)
class LocalVideo:
    sha256: str
    duration: float

    @classmethod
    def from_input(cls, value: object) -> "LocalVideo":
        if isinstance(value, dict):
            digest = value.get("sha256")
            if isinstance(digest, str) and FILE_DIGEST.fullmatch(digest):
                try:
                    duration = finite_seconds(value.get("duration"))
                except ValueError:
                    pass
                else:
                    if duration > 0:
                        return cls(digest, duration)
        raise RoomError(400, "Choose a playable local MP4 with a known duration.")

    def snapshot(self) -> dict:
        return {"sha256": self.sha256, "duration": self.duration}


@dataclass(frozen=True)
class VideoSource:
    kind: str
    title: str
    local_video: LocalVideo | None = None
    torrent_video: TorrentVideo | None = None

    @classmethod
    def from_input(cls, value: object) -> "VideoSource":
        if not isinstance(value, dict):
            raise RoomError(400, "Choose a video source before creating a room.")
        kind = value.get("kind")
        if kind in ("magnet", "torrent"):
            raise RoomError(400, "Check the torrent video before creating the room.")
        name = value.get("name")
        if kind == "video" and isinstance(name, str) and 0 < len(name) <= 255:
            if name.lower().endswith(".mp4") and not any(c in name for c in ("/", "\\", "\x00")):
                details = None
                if "local_video" in value:
                    details = LocalVideo.from_input(value["local_video"])
                return cls(kind, name, local_video=details)
        raise RoomError(400, "Choose a .torrent or MP4 file.")

    def snapshot(self) -> dict:
        result: dict = {"kind": self.kind, "title": self.title}
        if self.local_video is not None:
            result["local_video"] = self.local_video.snapshot()
        if self.torrent_video is not None:
            result["torrent_video"] = self.torrent_video.snapshot()
        return result


@dataclass
class Room:
    id: str
    invite_token: str
    source: VideoSource
    guest_token: str | None = None
    playback: Playback | None = None
    video: SharedVideo | None = None
    subtitles: SubtitleTracks = field(default_factory=SubtitleTracks)

    def snapshot(self) -> dict:
        source = self.source.snapshot()
        if self.video is not None:
            source["shared_video"] = True
        return {
            "id": self.id,
            "source": source,
            "guest_joined": self.guest_token is not None,
        }

    def host_snapshot(self, address: str | None) -> dict:
        code = f"wp1.{address}.{self.invite_token}" if address else None
        return {**self.snapshot(), "invite": code}


class RoomStore:
    """Holds the host's room and reserves its guest seat until the room ends."""

    def __init__(self, clock: Callable[[], float] = monotonic):
        self._lock = Lock()
        self._room: Room | None = None
        self._clock = clock

    def active(self, address: str | None) -> dict | None:
        with self._lock:
            return self._room.host_snapshot(address) if self._room else None

    def create(self, source: VideoSource, address: str, *, video: SharedVideo | None = None) -> dict:
        with self._lock:
            if self._room is not None:
                raise RoomError(409, "End the current room before starting another.")
            self._room = Room(secrets.token_urlsafe(16), secrets.token_urlsafe(24), source, video=video)
            details = source.local_video or source.torrent_video
            if details is not None:
                self._room.playback = Playback(details.duration, self._clock())
            return self._room.host_snapshot(address)

    def claim(self, invite: object, guest: object) -> dict:
        if not isinstance(invite, str) or not INVITE_TOKEN.fullmatch(invite):
            raise RoomError(404, "This invite is invalid or the room has ended.")
        if not isinstance(guest, str) or not RECONNECT_TOKEN.fullmatch(guest):
            raise RoomError(400, "Reopen the invite to get a new guest credential.")
        with self._lock:
            room = self._room
            if room is None or not secrets.compare_digest(room.invite_token, invite):
                raise RoomError(404, "This invite is invalid or the room has ended.")
            if room.guest_token is None:
                room.guest_token = guest
            elif not secrets.compare_digest(room.guest_token, guest):
                raise RoomError(409, "The guest seat in this room is already taken.")
            return room.snapshot()

    def host_playback(self, room_id: str, command: PlaybackCommand | None) -> dict:
        with self._lock:
            return self._playback(room_id, command)

    def guest_playback(
        self,
        room_id: object,
        invite: object,
        guest: object,
        command: PlaybackCommand | None,
    ) -> dict:
        with self._lock:
            self._authorized_guest(room_id, invite, guest)
            return self._playback(room_id, command)

    def authorize_torrent_guest(self, room_id: object, invite: object, guest: object) -> str:
        with self._lock:
            room = self._authorized_guest(room_id, invite, guest)
            if room.source.torrent_video is None:
                raise RoomError(404, "This room does not have a torrent.")
            return room.id

    def shared_video(self, room_id: str, *, seat: tuple[object, object] | None = None) -> SharedVideo:
        with self._lock:
            room = self._media_room(room_id, seat)
            if room.video is None:
                raise RoomError(404, "This room does not have a shared MP4.")
            return room.video

    def add_subtitle(self, room_id: str, track: SubtitleTrack) -> dict:
        with self._lock:
            room = self._host_room(room_id)
            if room.playback is None:
                raise RoomError(409, "This room has no playable video.")
            try:
                room.subtitles.add(track)
            except ValueError as error:
                raise RoomError(400, str(error)) from error
            return room.subtitles.snapshot()

    def subtitle(
        self, room_id: str, track_id: object, *, seat: tuple[object, object] | None = None,
    ) -> SubtitleTrack:
        with self._lock:
            room = self._media_room(room_id, seat)
            track = room.subtitles.tracks.get(track_id) if isinstance(track_id, str) else None
            if track is None:
                raise RoomError(404, "This subtitle track is unavailable.")
            return track

    def _media_room(self, room_id: str, seat: tuple[object, object] | None) -> Room:
        return self._host_room(room_id) if seat is None else self._authorized_guest(room_id, *seat)

    def _host_room(self, room_id: object) -> Room:
        room = self._room
        if room is None or room.id != room_id:
            raise RoomError(404, "This room has ended.")
        return room

    def _authorized_guest(self, room_id: object, invite: object, guest: object) -> Room:
        room = self._room
        if (
            room is None
            or room.id != room_id
            or not isinstance(invite, str)
            or not INVITE_TOKEN.fullmatch(invite)
            or not secrets.compare_digest(room.invite_token, invite)
        ):
            raise RoomError(404, "This invite is invalid or the room has ended.")
        if (
            room.guest_token is None
            or not isinstance(guest, str)
            or not RECONNECT_TOKEN.fullmatch(guest)
            or not secrets.compare_digest(room.guest_token, guest)
        ):
            raise RoomError(403, "This tab no longer has the guest seat.")
        return room

    def _playback(self, room_id: object, command: PlaybackCommand | None) -> dict:
        room = self._host_room(room_id)
        if room.playback is None:
            raise RoomError(409, "Choose a local MP4 in a new room to start synchronized playback.")
        if command is not None and command.action == "subtitle":
            try:
                room.subtitles.select(command.track_id)
            except ValueError as error:
                raise RoomError(400, str(error)) from error
            command = None
        return {**room.playback.snapshot(self._clock(), command), "subtitles": room.subtitles.snapshot()}

    def end(self, room_id: object) -> None:
        with self._lock:
            if self._room is None:
                return
            if self._room.id != room_id:
                raise RoomError(409, "This room has changed. Refresh and try again.")
            room = self._room
            self._room = None
        if room.video is not None:
            room.video.close()

    def close(self) -> None:
        with self._lock:
            room = self._room
            self._room = None
        if room is not None and room.video is not None:
            room.video.close()
