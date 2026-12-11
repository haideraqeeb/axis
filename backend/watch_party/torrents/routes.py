from flask import Blueprint, Response, abort, current_app, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge

from ..media.ranges import byte_range
from ..rooms.routes import json_body, room_error, verify_origin
from ..rooms.state import RoomError
from .job import PieceUnavailable
from .source import MAX_METAINFO

torrents = Blueprint("torrents", __name__, url_prefix="/api/torrents")
torrents.register_error_handler(RoomError, room_error)

@torrents.after_request
def local_response(response: Response) -> Response:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return response


@torrents.errorhandler(RequestEntityTooLarge)
def upload_too_large(_error):
    return jsonify(error="Choose a .torrent file of 4 MiB or less."), 413


@torrents.post("")
def prepare():
    manager = current_app.extensions["watch_party_torrents"]
    if request.is_json:
        source = json_body().get("magnet")
        return jsonify(manager.prepare("magnet", source).status()), 201
    verify_origin()
    if request.mimetype != "multipart/form-data":
        abort(415)
    request.max_content_length = MAX_METAINFO + 8192
    upload = request.files.get("torrent")
    if upload is None or not (upload.filename or "").lower().endswith(".torrent"):
        raise RoomError(400, "Choose a .torrent file.")
    data = upload.stream.read(MAX_METAINFO + 1)
    if len(data) > MAX_METAINFO:
        raise RequestEntityTooLarge
    return jsonify(manager.prepare("torrent", data).status()), 201


@torrents.get("/<stream_id>")
def status(stream_id: str):
    return jsonify(current_app.extensions["watch_party_torrents"].get(stream_id).status())


@torrents.post("/<stream_id>/file")
def select(stream_id: str):
    index = json_body().get("index")
    return jsonify(current_app.extensions["watch_party_torrents"].get(stream_id).select(index))


@torrents.delete("/<stream_id>")
def discard(stream_id: str):
    json_body()
    current_app.extensions["watch_party_torrents"].discard_draft(stream_id)
    return Response(status=204)


@torrents.route("/<stream_id>/stream", methods=["GET", "HEAD"])
def stream(stream_id: str):
    job = current_app.extensions["watch_party_torrents"].get(stream_id)
    file = job.selected
    if file is None:
        raise RoomError(409, "The selected torrent video is still being prepared.")
    headers = {"Accept-Ranges": "bytes", "X-Content-Type-Options": "nosniff"}
    requested = request.headers.get("Range")
    chosen = byte_range(requested, file.size) if requested is not None else (0, file.size)
    if chosen is None:
        headers["Content-Range"] = f"bytes */{file.size}"
        return Response(status=416, headers=headers)
    start, stop = chosen
    headers["Content-Length"] = str(stop - start)
    if requested is not None:
        headers["Content-Range"] = f"bytes {start}-{stop - 1}/{file.size}"
    status_code = 206 if requested is not None else 200
    if request.method == "HEAD":
        return Response(status=status_code, headers=headers, mimetype="video/mp4")

    chunks = job.chunks(start, stop)
    try:
        first = next(chunks)
    except PieceUnavailable:
        return Response(status=503, headers={"Retry-After": "2"})

    def body():
        yield first
        try:
            yield from chunks
        except PieceUnavailable:
            # The browser can retry the incomplete response from the needed offset.
            return

    response = Response(body(), status=status_code, headers=headers, mimetype="video/mp4")
    response.call_on_close(chunks.close)
    return response
