from pathlib import Path
from tempfile import NamedTemporaryFile

from .subdl import SubdlError

MAX_KEY_LENGTH = 256


class SubdlCredentials:
    def __init__(self, profile: Path):
        self._path = profile / "subdl.key"

    def read(self) -> str | None:
        try:
            with self._path.open(encoding="utf-8") as file:
                key = file.read(MAX_KEY_LENGTH + 1)
        except FileNotFoundError:
            return None
        except (OSError, UnicodeError):
            raise SubdlError("Could not read the saved SubDL key.", 500) from None
        if len(key) > MAX_KEY_LENGTH:
            raise SubdlError("The saved SubDL key is invalid. Replace it in Settings.", 500)
        return key or None

    def save(self, key: object) -> None:
        if not isinstance(key, str) or not 0 < len(key.strip()) <= MAX_KEY_LENGTH:
            raise SubdlError("Enter your SubDL API key.", 400)
        try:
            self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            file = NamedTemporaryFile(dir=self._path.parent, delete=False, mode="w", encoding="utf-8")
            temporary = Path(file.name)
            try:
                with file:
                    file.write(key.strip())
                temporary.replace(self._path)
            finally:
                temporary.unlink(missing_ok=True)
        except (OSError, UnicodeError):
            raise SubdlError("Could not save the SubDL key on this computer.", 500) from None

    def remove(self) -> None:
        try:
            self._path.unlink(missing_ok=True)
        except OSError:
            raise SubdlError("Could not remove the saved SubDL key.", 500) from None
