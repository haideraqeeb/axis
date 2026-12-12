import json
import re
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
from io import BytesIO
from pathlib import PureWindowsPath
from urllib.parse import urlencode
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zlib import error as DeflateError

from .tracks import MAX_SUBTITLE_SIZE, SubtitleTrack

API_HOST = "api.subdl.com"
DOWNLOAD_HOST = "dl.subdl.com"
MAX_RESULTS = 30
MAX_ARCHIVE_SIZE = 2 * 1024 * 1024
SUBTITLE_EXTENSIONS = {".srt", ".vtt"}
DOWNLOAD_PATH = re.compile(r"/subtitle/[\w-]{1,100}(?:\.zip|/[\w-]{1,100})", re.ASCII)


class SubdlError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def _get(host: str, path: str, limit: int) -> bytes:
    try:
        with closing(HTTPSConnection(host, timeout=8)) as connection:
            connection.request("GET", path, headers={"User-Agent": "WatchParty"})
            with connection.getresponse() as response:
                if response.status in (401, 403) and host == API_HOST:
                    raise SubdlError("SubDL rejected the API key. Check the key in your SubDL account.", 401)
                if response.status == 429:
                    raise SubdlError("SubDL’s request limit was reached. Try again later.", 429)
                if response.status != 200:
                    raise SubdlError("SubDL could not complete this request. Try again later.")
                content = response.read(limit + 1)
    except (OSError, HTTPException):
        raise SubdlError("Could not reach SubDL. Check your internet connection and try again.") from None
    if len(content) > limit:
        raise SubdlError("The response from SubDL was too large. Try a different search or subtitle.")
    return content


def _text(value: object, maximum: int = 255) -> str:
    return value.strip()[:maximum] if isinstance(value, str) else ""


def search(api_key: str, query: str, language: str) -> dict:
    params = {
        "api_key": api_key, "type": "movie", "subs_per_page": MAX_RESULTS, "unpack": 1,
        "client": "custom_integration",
    }
    if re.fullmatch(r"tt[0-9]{7,12}", query, re.IGNORECASE):
        params["imdb_id"] = query.lower()
    elif PureWindowsPath(query).suffix.lower() in {".mp4", ".mkv", ".avi", ".mov", ".webm"}:
        params["file_name"] = query
    elif match := re.fullmatch(r"(.+?)\s+\((\d{4})\)", query):
        params["film_name"], params["year"] = match.groups()
    else:
        params["film_name"] = query
    if language:
        params["languages"] = language

    try:
        response = json.loads(_get(API_HOST, "/api/v1/subtitles?" + urlencode(params), 1024 * 1024))
    except ValueError:
        raise SubdlError("SubDL returned an unreadable search response.") from None
    if not isinstance(response, dict):
        raise SubdlError("SubDL returned an unreadable search response.")
    if response.get("status") is not True:
        reason = _text(response.get("error")).lower()
        if "key" in reason:
            raise SubdlError("SubDL rejected the API key. Check the key in your SubDL account.", 401)
        if any(phrase in reason for phrase in ("not found", "no result", "no subtitle")):
            return {"movie": "", "subtitles": []}
        raise SubdlError("SubDL could not search for subtitles. Try again later.")
    matches = response.get("results")
    movie = ""
    if isinstance(matches, list) and matches and isinstance(matches[0], dict):
        movie = _text(matches[0].get("name"))
        year = matches[0].get("year")
        if movie and re.fullmatch(r"\d{4}", str(year)):
            movie = f"{movie} ({year})"

    subtitles = response.get("subtitles", [])
    if not isinstance(subtitles, list):
        raise SubdlError("SubDL returned an unreadable search response.")
    results = {}
    for entry in subtitles:
        if not isinstance(entry, dict):
            continue
        release = _text(entry.get("release_name")) or _text(entry.get("name"))
        files = entry.get("unpack_files")
        candidates = files if isinstance(files, list) and files else [entry]
        for file in candidates:
            if not isinstance(file, dict):
                continue
            path = _text(file.get("url"))
            name = _text(file.get("name"))
            if not DOWNLOAD_PATH.fullmatch(path):
                continue
            if not path.endswith(".zip") and PureWindowsPath(name).suffix.lower() not in SUBTITLE_EXTENSIONS:
                continue
            language_name = (_text(entry.get("language"), 40) or _text(file.get("language"), 40)
                             or _text(entry.get("lang"), 40) or language)
            results[path] = {
                "path": path, "name": name, "release": _text(file.get("release_name")) or release or name,
                "language": language_name, "hearing_impaired": file.get("hi", entry.get("hi")) is True,
            }
            if len(results) == MAX_RESULTS:
                return {"movie": movie, "subtitles": list(results.values())}
    return {"movie": movie, "subtitles": list(results.values())}


def download(path: object, name: object) -> SubtitleTrack:
    if not isinstance(path, str) or not DOWNLOAD_PATH.fullmatch(path):
        raise SubdlError("Choose a subtitle from the SubDL search results.", 400)
    if path.endswith(".zip"):
        archive = _get(DOWNLOAD_HOST, path, MAX_ARCHIVE_SIZE)
        filename, content = _unpack(archive)
    else:
        filename = _text(name)
        if PureWindowsPath(filename).suffix.lower() not in SUBTITLE_EXTENSIONS:
            raise SubdlError("Choose an SRT or WebVTT subtitle from SubDL.", 400)
        content = _get(DOWNLOAD_HOST, path, MAX_SUBTITLE_SIZE)
    try:
        track = SubtitleTrack.parse(filename, content)
    except ValueError as error:
        raise SubdlError(str(error)) from error
    # The same download selects its existing track if an import is retried.
    return replace(track, id=sha256(f"subdl:{path}".encode()).hexdigest()[:32])


def _unpack(archive: bytes) -> tuple[str, bytes]:
    try:
        with ZipFile(BytesIO(archive)) as subtitles:
            files = [file for file in subtitles.infolist() if not file.is_dir()
                     and PureWindowsPath(file.filename).suffix.lower() in SUBTITLE_EXTENSIONS
                     and not file.filename.startswith("__MACOSX/")]
            if len(files) != 1:
                raise SubdlError("This archive needs a single SRT or WebVTT file. Choose another result.")
            file = files[0]
            if file.file_size > MAX_SUBTITLE_SIZE:
                raise SubdlError("Choose a subtitle file of 512 KiB or less.")
            if file.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
                raise SubdlError("SubDL returned an unsupported subtitle archive. Choose another result.")
            with subtitles.open(file) as subtitle:
                return file.filename, subtitle.read(MAX_SUBTITLE_SIZE + 1)
    except (BadZipFile, OSError, RuntimeError, DeflateError, ValueError):
        raise SubdlError("SubDL returned an unreadable subtitle archive. Choose another result.") from None
