import base64
from concurrent.futures import Future
from dataclasses import dataclass
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from threading import Condition, Thread
from time import monotonic

import libtorrent as lt

from ..rooms.state import RoomError
from .source import MAX_METAINFO, TorrentVideo

PIECE_WAIT = 8
READ_AHEAD = 4 * 1024 * 1024
DHT_RETRY_DELAY = 15


class PieceUnavailable(Exception):
    """The requested data did not become available before the HTTP deadline."""


@dataclass(frozen=True)
class VideoFile:
    index: int
    path: str
    size: int
    offset: int

    def snapshot(self) -> dict:
        return {"index": self.index, "path": self.path, "size": self.size}


def torrent_params(kind: str, source: str | bytes):
    try:
        if kind == "magnet" and isinstance(source, str):
            if not source.startswith("magnet:?") or len(source) > 4096:
                raise ValueError
            return lt.parse_magnet_uri(source)
        if kind == "torrent" and isinstance(source, bytes) and 0 < len(source) <= MAX_METAINFO:
            return lt.load_torrent_buffer(source)
    except (RuntimeError, ValueError, OverflowError):
        pass
    raise RoomError(400, "Enter a valid magnet link or choose a valid .torrent file.")


class TorrentJob:
    def __init__(self, kind: str, source: str | bytes, settings: dict, expected: TorrentVideo | None):
        params = torrent_params(kind, source)
        self.id = token_urlsafe(24)
        self.kind = kind
        self.source = source
        self.expected = expected
        self.selected: VideoFile | None = None
        self._files: dict[int, VideoFile] | None = None
        self._hashes = ("", "")
        self._piece_length = 0
        self._file_count = 0
        self._pending_priorities: list[int] | None = None
        self._tracker_count = len(params.trackers)
        self._dht_retry_at = (
            monotonic() + DHT_RETRY_DELAY
            if kind == "magnet" and not self._tracker_count and settings.get("enable_dht", True)
            else None
        )
        self._error: str | None = None
        self._changed = Condition()
        self._closed = False
        self._windows: dict[object, range] = {}
        self._deadlines: dict[int, int] = {}
        self._reads: dict[int, Future] = {}
        self._waiting = 0
        self._stalled = False
        self._directory = TemporaryDirectory(prefix="watch-party-torrent-")
        self.session = None
        try:
            self.session = lt.session(settings)
            params.save_path = self._directory.name
            # Keep seeds connected for metadata while deferring all payload requests.
            params.flags |= lt.torrent_flags.upload_mode
            params.flags &= ~(
                lt.torrent_flags.auto_managed | lt.torrent_flags.paused | lt.torrent_flags.default_dont_download
            )
            params.file_priorities = []
            self.handle = self.session.add_torrent(params)
            self._worker = Thread(target=self._alerts, name="watch-party-torrent", daemon=True)
            self._worker.start()
        except (RuntimeError, OSError) as error:
            self.session = None
            self._directory.cleanup()
            raise RoomError(503, "The local BitTorrent session could not start.") from error

    def payload(self) -> dict:
        if self.kind == "magnet":
            return {"kind": "magnet", "data": self.source}
        return {"kind": "torrent", "data": base64.b64encode(self.source).decode("ascii")}

    def _inspect(self) -> None:
        if self._files is not None or not self.handle.status().has_metadata:
            return
        info = self.handle.torrent_file()
        if info is None:
            return
        storage = info.files()
        self._file_count = storage.num_files()
        self._files = {}
        if any(storage.file_flags(i) & lt.file_storage.flag_symlink for i in range(storage.num_files())):
            self._error = "This torrent contains symbolic links."
            return
        for index in range(storage.num_files()):
            path = storage.file_path(index)
            size = storage.file_size(index)
            if size and path.lower().endswith(".mp4") and not storage.file_flags(index) & lt.file_storage.flag_pad_file:
                self._files[index] = VideoFile(index, path, size, storage.file_offset(index))
        hashes = info.info_hashes()
        self._hashes = (str(hashes.v1) if hashes.has_v1() else "", str(hashes.v2) if hashes.has_v2() else "")
        self._piece_length = info.piece_length()
        if self.expected:
            file = self._files.get(self.expected.index)
            if self._hashes != self.expected.hashes or file is None or file.size != self.expected.size:
                self._error = "The torrent does not match the video selected by the host."
            else:
                self._select(file)
        elif len(self._files) == 1:
            self._select(next(iter(self._files.values())))

    def _select(self, file: VideoFile) -> None:
        priorities = [0] * self._file_count
        priorities[file.index] = 1
        self.handle.prioritize_files(priorities)
        self._pending_priorities = priorities
        self.selected = file

    def select(self, index: object) -> dict:
        with self._changed:
            self._ensure_open()
            self._inspect()
            file = self._files.get(index) if self._files is not None and type(index) is int else None
            if self.expected or self._error or file is None:
                raise RoomError(400, "Choose a compatible MP4 from this torrent.")
            if self.selected is not None and self.selected != file:
                raise RoomError(409, "Load the torrent again to choose a different video.")
            if self.selected is None:
                self._select(file)
            return self._status()

    def descriptor(self, duration: float) -> tuple[str, TorrentVideo]:
        with self._changed:
            self._ensure_open()
            file = self.selected
            if file is None or self._error:
                raise RoomError(409, "Select a playable torrent video before creating the room.")
            title = file.path.replace("\\", "/").rsplit("/", 1)[-1]
            return title[:255], TorrentVideo(self._hashes, file.index, file.size, duration)

    def status(self) -> dict:
        with self._changed:
            self._ensure_open()
            self._inspect()
            return self._status()

    def _ensure_open(self) -> None:
        if self._closed:
            raise RoomError(404, "This local torrent session has ended.")

    def _status(self) -> dict:
        stats = self.handle.status()
        missing_data = bool(self._waiting) or self._stalled
        state = "ready"
        if self._error:
            state = "error"
        elif self._files is not None and not self._files:
            state = "unsupported"
        elif (self._files is None or missing_data) and not stats.num_peers:
            state = "waiting_for_peers"
        elif self._files is None:
            state = "metadata"
        elif missing_data:
            state = "buffering"
        return {
            "id": self.id, "state": state, "peers": stats.num_peers, "error": self._error,
            "known_peers": stats.list_peers,
            "tracker_count": self._tracker_count,
            "range_stalled": self._stalled,
            "files": [file.snapshot() for file in self._files.values()] if self._files is not None else None,
            "stream_url": f"/api/torrents/{self.id}/stream" if self.selected is not None and not self._error else None,
        }

    def _alerts(self) -> None:
        while True:
            self.session.wait_for_alert(150)
            with self._changed:
                if self._closed:
                    return
                for alert in self.session.pop_alerts():
                    if isinstance(alert, lt.read_piece_alert):
                        future = self._reads.pop(alert.piece, None)
                        if future is not None:
                            if alert.error.value():
                                future.set_exception(PieceUnavailable())
                            else:
                                future.set_result(alert.buffer)
                    elif isinstance(alert, (lt.file_error_alert, lt.torrent_error_alert)):
                        self._error = "BitTorrent could not read or store the video on this laptop."
                if self._dht_retry_at is not None and monotonic() >= self._dht_retry_at:
                    self._dht_retry_at = None
                    # The first lookup may have run before the DHT routing table was ready.
                    if not self._error and not self.handle.status().has_metadata:
                        self.handle.force_dht_announce()
                if (
                    self._pending_priorities is not None and not self._error
                    and self.handle.get_file_priorities() == self._pending_priorities
                ):
                    self._pending_priorities = None
                    self._update_windows()
                    self.handle.unset_flags(lt.torrent_flags.upload_mode)
                self._changed.notify_all()

    def _update_windows(self) -> None:
        if self._pending_priorities is not None:
            return
        deadlines: dict[int, int] = {}
        for window in self._windows.values():
            for priority, piece in enumerate(window):
                deadlines[piece] = min(deadlines.get(piece, priority), priority)
        for piece in self._deadlines.keys() - deadlines.keys():
            self.handle.reset_piece_deadline(piece)
        for piece, priority in deadlines.items():
            if self._deadlines.get(piece) != priority and not self.handle.have_piece(piece):
                self.handle.set_piece_deadline(piece, priority * 200)
        self._deadlines = deadlines

    def chunks(self, start: int, stop: int):
        reader = object()
        with self._changed:
            if self._closed or self.selected is None:
                raise PieceUnavailable
            position = self.selected.offset + start
            end = self.selected.offset + stop
            piece_length = self._piece_length
        try:
            while position < end:
                piece, offset = divmod(position, piece_length)
                final_piece = (min(end, position + READ_AHEAD) - 1) // piece_length
                data = self._read(reader, range(piece, final_piece + 1))
                count = min(len(data) - offset, end - position)
                if count <= 0:
                    raise PieceUnavailable
                yield data[offset:offset + count]
                position += count
        finally:
            with self._changed:
                self._windows.pop(reader, None)
                if not self._closed and not self._error:
                    self._update_windows()

    def _read(self, reader: object, window: range) -> bytes:
        deadline = monotonic() + PIECE_WAIT
        piece = window.start
        with self._changed:
            self._waiting += 1
            try:
                if self._closed or self._error:
                    raise PieceUnavailable
                self._windows[reader] = window
                self._update_windows()
                future = None
                while not self._closed and not self._error:
                    if future is None and self.handle.have_piece(piece):
                        future = self._reads.get(piece)
                        if future is None:
                            future = self._reads[piece] = Future()
                            self.handle.read_piece(piece)
                    if future is not None and future.done():
                        data = future.result()
                        self._stalled = False
                        return data
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        break
                    self._changed.wait(remaining)
                self._stalled = True
                raise PieceUnavailable
            finally:
                self._waiting -= 1

    def close(self) -> None:
        with self._changed:
            self._closed = True
            self._changed.notify_all()
        self._worker.join()
        self.session = None
        self._directory.cleanup()
