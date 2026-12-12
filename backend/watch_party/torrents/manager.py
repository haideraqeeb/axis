import base64
from dataclasses import dataclass
from threading import Event, Lock, Thread
from time import monotonic
from typing import Callable

import libtorrent as lt

from ..rooms.state import RoomError
from .job import TorrentJob
from .source import MAX_METAINFO, TorrentVideo

IDLE_SECONDS = 600
DHT_BOOTSTRAP_NODES = "dht.libtorrent.org:25401,dht.transmissionbt.com:6881,router.bittorrent.com:6881"


@dataclass
class Download:
    job: TorrentJob
    touched: float
    room_id: str | None = None
    hosted: bool = False
    guest: str | None = None


class TorrentManager:
    """Owns downloads independently of browser refreshes."""

    def __init__(self, settings: dict | None = None):
        self._settings = {
            "listen_interfaces": "0.0.0.0:0,[::]:0",
            "dht_bootstrap_nodes": DHT_BOOTSTRAP_NODES,
            "alert_mask": lt.alert.category_t.error_notification | lt.alert.category_t.storage_notification,
            **(settings or {}),
        }
        self._lock = Lock()
        self._downloads: dict[str, Download] = {}
        self._shutdown = Event()
        self._reaper: Thread | None = None

    def _start(self, kind: str, data: str | bytes, expected: TorrentVideo | None = None) -> Download:
        if self._shutdown.is_set():
            raise RoomError(503, "The local app is shutting down.")
        if len(self._downloads) >= 8:
            raise RoomError(503, "Close an unused torrent or room before starting another.")
        job = TorrentJob(kind, data, self._settings, expected)
        download = Download(job, monotonic())
        self._downloads[job.id] = download
        if self._reaper is None:
            self._reaper = Thread(target=self._reap_idle, name="watch-party-torrent-cleanup", daemon=True)
            self._reaper.start()
        return download

    def prepare(self, kind: str, data: str | bytes) -> TorrentJob:
        with self._lock:
            return self._start(kind, data).job

    def get(self, stream_id: object) -> TorrentJob:
        with self._lock:
            return self._lookup(stream_id).job

    def _lookup(self, stream_id: object) -> Download:
        item = self._downloads.get(stream_id) if isinstance(stream_id, str) else None
        if item is None:
            raise RoomError(404, "This local torrent session has ended.")
        item.touched = monotonic()
        return item

    def host(self, stream_id: object, duration: float, create_room: Callable) -> dict:
        with self._lock:
            download = self._lookup(stream_id)
            if download.room_id is not None:
                raise RoomError(409, "This torrent is already in a room.")
            title, video = download.job.descriptor(duration)
            room = create_room(download.job.kind, title, video)
            download.room_id = room["id"]
            download.hosted = True
            return {**room, "torrent_session": download.job.id}

    def _find_room(self, room_id: object, hosted: bool) -> Download | None:
        return next(
            (item for item in self._downloads.values() if item.room_id == room_id and item.hosted == hosted),
            None,
        )

    def room_stream(self, room_id: str, *, hosted: bool) -> str | None:
        with self._lock:
            item = self._find_room(room_id, hosted)
            if item is None:
                return None
            item.touched = monotonic()
            return item.job.id

    def peer_source(self, room_id: str) -> dict:
        with self._lock:
            item = self._find_room(room_id, True)
            if item is None:
                raise RoomError(404, "This torrent room has ended.")
            return item.job.payload()

    def guest(self, room_id: str, guest: str, source: dict, expected: TorrentVideo) -> str:
        with self._lock:
            item = self._find_room(room_id, False)
            if item is None:
                kind, data = source.get("kind"), source.get("data")
                if not isinstance(data, str):
                    raise RoomError(502, "The host did not provide usable torrent metadata.")
                if kind == "torrent":
                    if len(data) > ((MAX_METAINFO + 2) // 3) * 4:
                        raise RoomError(502, "The host's torrent metadata is too large.")
                    try:
                        data = base64.b64decode(data, validate=True)
                    except ValueError:
                        raise RoomError(502, "The host returned invalid torrent metadata.") from None
                item = self._start(kind, data, expected)
                item.room_id = room_id
                item.guest = guest
            item.touched = monotonic()
            return item.job.id

    def discard_draft(self, stream_id: str) -> None:
        with self._lock:
            item = self._downloads.get(stream_id)
            if item is None or item.room_id is not None:
                return
            del self._downloads[stream_id]
        item.job.close()

    def end(self, room_id: object, *, hosted: bool, guest: object = None) -> None:
        if room_id is None:
            return
        with self._lock:
            item = self._find_room(room_id, hosted)
            if item is None or (not hosted and item.guest != guest):
                return
            del self._downloads[item.job.id]
        item.job.close()

    def _reap_idle(self) -> None:
        while not self._shutdown.wait(30):
            cutoff = monotonic() - IDLE_SECONDS
            with self._lock:
                idle = [item for item in self._downloads.values() if not item.hosted and item.touched < cutoff]
                for item in idle:
                    del self._downloads[item.job.id]
            for item in idle:
                item.job.close()

    def close(self) -> None:
        self._shutdown.set()
        with self._lock:
            jobs = list(self._downloads.values())
            self._downloads.clear()
        for item in jobs:
            item.job.close()
        if self._reaper is not None:
            self._reaper.join()
