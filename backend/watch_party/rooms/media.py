import re
from http.client import HTTPException
from urllib.parse import unquote

from flask import Blueprint, Response, abort, current_app, jsonify, request
from werkzeug.exceptions import ClientDisconnected, RequestEntityTooLarge

from ..media.ranges import byte_range
from ..media.shared import CHUNK_SIZE, SharedVideo
from ..subtitles import subdl
from ..subtitles.tracks import MAX_SUBTITLE_SIZE, SubtitleTrack
from ..sync.playback import finite_seconds
from .routes import MEDIA_COOKIE, json_body, peer_body, room_error, verify_origin
from .state import RECONNECT_TOKEN, ROOM_ID, LocalVideo, RoomError, VideoSource, invite_parts

media = Blueprint("room_media", __name__, url_prefix="/api/rooms")
media.register_error_handler(RoomError, room_error)
media.register_error_handler(subdl.SubdlError, room_error)


@media.after_request
def private_response(response: Response) -> Response:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@media.post("/current/video")
def create_shared_room():
    verify_origin()
    if request.mimetype != "video/mp4":
        abort(415)
    size = request.content_length
    if not size:
        raise RoomError(400, "Choose a nonempty MP4 file.")
    try:
        name = unquote(request.headers.get("X-Watch-Party-Filename", ""), errors="strict")
        duration = finite_seconds(float(request.headers.get("X-Watch-Party-Duration", "")))
        if duration <= 0:
            raise ValueError
    except ValueError:
        raise RoomError(400, "Choose a playable MP4 with a known duration.") from None
    source = VideoSource.from_input({"kind": "video", "name": name})
    network = current_app.extensions["watch_party_network"]
    address = network.room_address()
    if not address:
        raise RoomError(503, "Connect to Tailscale before creating a room.")
    store = current_app.extensions["watch_party_rooms"]
    if store.active(address) is not None:
        raise RoomError(409, "End the current room before starting another.")
    try:
        video = SharedVideo.copy_from(request.stream, size)
    except (ClientDisconnected, ValueError):
        raise RoomError(400, "The MP4 upload was incomplete. Choose the file and try again.") from None
    except OSError:
        raise RoomError(507, "Could not save the temporary MP4. Check the host’s free disk space.") from None
    try:
        source = VideoSource(source.kind, source.title, LocalVideo(video.sha256, duration))
        room = store.create(source, address, video=video)
    except BaseException:
        video.close()
        raise
    return jsonify(room=room), 201


def _video_response(video: SharedVideo) -> Response:
    headers = {"Accept-Ranges": "bytes"}
    requested = request.headers.get("Range")
    span = byte_range(requested, video.size) if requested is not None else (0, video.size)
    if span is None:
        return Response(status=416, headers={**headers, "Content-Range": f"bytes */{video.size}"})
    start, stop = span
    headers["Content-Length"] = str(stop - start)
    if requested is not None:
        headers["Content-Range"] = f"bytes {start}-{stop - 1}/{video.size}"
    body = None if request.method == "HEAD" else video.chunks(start, stop)
    return Response(body, 206 if requested is not None else 200, headers, mimetype="video/mp4")


@media.get("/current/<room_id>/video")
def host_video(room_id: str) -> Response:
    store = current_app.extensions["watch_party_rooms"]
    return _video_response(store.shared_video(room_id))


@media.route("/peer/video", methods=["POST", "HEAD"])
def peer_video() -> Response:
    body = peer_body()
    store = current_app.extensions["watch_party_rooms"]
    return _video_response(store.shared_video(
        body.get("room_id"), seat=(body.get("invite"), body.get("guest")),
    ))


@media.errorhandler(RequestEntityTooLarge)
def subtitle_too_large(_error):
    return jsonify(error="Choose a subtitle file of 512 KiB or less."), 413


@media.post("/current/<room_id>/subtitles")
def add_subtitle(room_id: str):
    verify_origin()
    if request.mimetype != "multipart/form-data":
        abort(415)
    request.max_content_length = MAX_SUBTITLE_SIZE + 8192
    file = request.files.get("subtitle")
    if file is None or not file.filename:
        raise RoomError(400, "Choose an SRT or WebVTT subtitle file.")
    data = file.stream.read(MAX_SUBTITLE_SIZE + 1)
    if len(data) > MAX_SUBTITLE_SIZE:
        raise RequestEntityTooLarge
    try:
        track = SubtitleTrack.parse(file.filename, data)
    except ValueError as error:
        raise RoomError(400, str(error)) from error
    store = current_app.extensions["watch_party_rooms"]
    return jsonify(subtitles=store.add_subtitle(room_id, track)), 201


@media.get("/current/<room_id>/subtitles/<track_id>")
def host_subtitle(room_id: str, track_id: str) -> Response:
    store = current_app.extensions["watch_party_rooms"]
    return Response(store.subtitle(room_id, track_id).content, content_type="text/vtt; charset=utf-8")


@media.post("/current/<room_id>/subtitles/subdl/search")
def search_subdl(room_id: str) -> Response:
    body = json_body()
    query, language = body.get("query"), body.get("language")
    if not isinstance(query, str) or not 0 < len(query.strip()) <= 255:
        raise RoomError(400, "Enter a movie title, video filename, or IMDb ID.")
    if not isinstance(language, str) or not re.fullmatch(r"[A-Z]{0,3}", language):
        raise RoomError(400, "Choose a subtitle language.")
    current_app.extensions["watch_party_rooms"].host_playback(room_id, None)
    api_key = current_app.extensions["watch_party_subdl"].read()
    if api_key is None:
        raise RoomError(409, "Save a SubDL API key in Settings to search for subtitles.")
    return jsonify(subdl.search(api_key, query.strip(), language))


@media.post("/current/<room_id>/subtitles/subdl/import")
def import_subdl(room_id: str):
    body = json_body()
    store = current_app.extensions["watch_party_rooms"]
    store.host_playback(room_id, None)
    track = subdl.download(body.get("path"), body.get("name"))
    return jsonify(subtitles=store.add_subtitle(room_id, track)), 201


@media.route("/peer/subtitle", methods=["POST", "HEAD"])
def peer_subtitle() -> Response:
    body = peer_body()
    store = current_app.extensions["watch_party_rooms"]
    track = store.subtitle(
        body.get("room_id"), body.get("track_id"), seat=(body.get("invite"), body.get("guest")),
    )
    return Response(track.content, content_type="text/vtt; charset=utf-8")


def _guest_media(room_id: str, track_id: str | None = None) -> Response:
    code, _, guest = request.cookies.get(MEDIA_COOKIE, "").rpartition(".")
    if not ROOM_ID.fullmatch(room_id) or not RECONNECT_TOKEN.fullmatch(guest):
        raise RoomError(403, "Join this room to open its media.")
    address, invite = invite_parts(code)
    network = current_app.extensions["watch_party_network"]
    details = {"room_id": room_id, "invite": invite, "guest": guest}
    if track_id is not None:
        details["track_id"] = track_id
    connection, upstream = network.open_room_media(
        address, details, method=request.method, byte_range=request.headers.get("Range") if track_id is None else None,
    )
    if upstream.status not in (200, 206, 416):
        connection.close()
        if upstream.status in (403, 404):
            raise RoomError(upstream.status, "This room media is no longer available.")
        raise RoomError(502, "Could not load the host’s media. Check that both apps are connected.")

    expected_type = "video/mp4" if track_id is None else "text/vtt"
    content_type = upstream.getheader("Content-Type", "")
    if upstream.status != 416 and content_type.split(";", 1)[0].strip() != expected_type:
        connection.close()
        raise RoomError(502, "The host returned an invalid media response.")
    headers = {"Content-Type": content_type}
    for field in ("Accept-Ranges", "Content-Range", "Content-Length"):
        if (value := upstream.getheader(field)) is not None:
            headers[field] = value

    def body():
        try:
            while chunk := upstream.read1(CHUNK_SIZE):
                yield chunk
        except (OSError, HTTPException):
            # Keep the original Content-Length so the browser detects a truncated stream.
            return
        finally:
            connection.close()

    if request.method == "HEAD":
        connection.close()
        return Response(status=upstream.status, headers=headers)
    response = Response(body(), upstream.status, headers)
    response.call_on_close(connection.close)
    return response


@media.get("/guest/<room_id>/video")
def guest_video(room_id: str) -> Response:
    return _guest_media(room_id)


@media.get("/guest/<room_id>/subtitles/<track_id>")
def guest_subtitle(room_id: str, track_id: str) -> Response:
    return _guest_media(room_id, track_id)
