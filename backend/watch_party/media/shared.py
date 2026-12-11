from hashlib import sha256
from tempfile import TemporaryFile
from threading import Lock
from typing import BinaryIO, Iterator

CHUNK_SIZE = 256 * 1024


class SharedVideo:
    """An open temporary copy owned by the active host room."""

    def __init__(self, file: BinaryIO, size: int, digest: str):
        self._file = file
        self._lock = Lock()
        self.size = size
        self.sha256 = digest

    @classmethod
    def copy_from(cls, stream: BinaryIO, size: int) -> "SharedVideo":
        file = TemporaryFile()
        digest = sha256()
        remaining = size
        try:
            while remaining:
                chunk = stream.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    raise ValueError("Incomplete MP4 upload")
                file.write(chunk)
                digest.update(chunk)
                remaining -= len(chunk)
            file.flush()
            return cls(file, size, digest.hexdigest())
        except BaseException:
            file.close()
            raise

    def chunks(self, start: int, stop: int) -> Iterator[bytes]:
        while start < stop:
            with self._lock:
                if self._file.closed:
                    return
                self._file.seek(start)
                chunk = self._file.read(min(CHUNK_SIZE, stop - start))
            if not chunk:
                return
            yield chunk
            start += len(chunk)

    def close(self) -> None:
        with self._lock:
            self._file.close()
