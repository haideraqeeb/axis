from dataclasses import dataclass
from math import isfinite
from re import fullmatch

MAX_METAINFO = 4 * 1024 * 1024
METADATA_RESPONSE_LIMIT = 6 * 1024 * 1024


@dataclass(frozen=True)
class TorrentVideo:
    hashes: tuple[str, str]
    index: int
    size: int
    duration: float

    def snapshot(self) -> dict:
        return {
            "hashes": list(self.hashes), "index": self.index,
            "size": self.size, "duration": self.duration,
        }

    @classmethod
    def from_snapshot(cls, data: dict) -> "TorrentVideo":
        v1, v2 = data["hashes"]
        index, size, duration = data["index"], data["size"], data["duration"]
        if (
            not isinstance(v1, str) or not isinstance(v2, str) or not (v1 or v2)
            or (v1 and not fullmatch(r"[0-9a-f]{40}", v1))
            or (v2 and not fullmatch(r"[0-9a-f]{64}", v2))
            or type(index) is not int or index < 0 or type(size) is not int or size <= 0
            or type(duration) not in (int, float) or not isfinite(duration) or duration <= 0
        ):
            raise ValueError("Invalid torrent video descriptor.")
        return cls((v1, v2), index, size, duration)
