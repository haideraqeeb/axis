import secrets

from flask import Blueprint, Response, abort, current_app, jsonify, request

from ..sync.playback import PlaybackCommand, finite_seconds
from ..torrents.source import TorrentVideo
from .state import RECONNECT_TOKEN, ROOM_ID, RoomError, VideoSource, invite_parts

rooms = Blueprint("rooms", __name__, url_prefix="/api/rooms")
MEDIA_COOKIE = "watch_party_seat"


@rooms.after_request
def prevent_caching(response: Response) -> Response:
    response.headers["Cache-Control"] = "no-store"
    return response


@rooms.errorhandler(RoomError)
def room_error(error: RoomError):
    return jsonify(error=str(error)), error.status


def verify_origin() -> None:
    origin = request.headers.get("Origin")
    if origin is not None and origin != request.host_url.rstrip("/"):
        abort(403)


def json_body(*, local: bool = True) -> dict:
    if local:
        verify_origin()
    if not request.is_json:
        raise RoomError(400, "Send a JSON room request.")
    request.max_content_length = 8192
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise RoomError(400, "Send a valid room request.")
    return data


@rooms.get("/current")
def current_room() -> Response:
    network = current_app.extensions["watch_party_network"]
    store = current_app.extensions["watch_party_rooms"]
    room = store.active(network.room_address())
    if room and "torrent_video" in room["source"]:
        manager = current_app.extensions["watch_party_torrents"]
        room["torrent_session"] = manager.room_stream(room["id"], hosted=True)
    return jsonify(room=room)


@rooms.post("/current")
def create_room():
    body = json_body()
    network = current_app.extensions["watch_party_network"]
    address = network.room_address()
    if not address:
        raise RoomError(503, "Connect to Tailscale before creating a room.")
    store = current_app.extensions["watch_party_rooms"]
    if "torrent_session" in body:
        try:
            duration = finite_seconds(body.get("duration"))
            if duration <= 0:
                raise ValueError
        except ValueError:
            raise RoomError(400, "Wait until the browser can read the video's duration.") from None
        manager = current_app.extensions["watch_party_torrents"]
        room = manager.host(
            body["torrent_session"], duration,
            lambda kind, title, video: store.create(VideoSource(kind, title, torrent_video=video), address),
        )
        return jsonify(room=room), 201
    source = VideoSource.from_input(body.get("source"))
    return jsonify(room=store.create(source, address)), 201


@rooms.delete("/current")
def end_room() -> Response:
    room_id = json_body().get("id")
    store = current_app.extensions["watch_party_rooms"]
    store.end(room_id)
    current_app.extensions["watch_party_torrents"].end(room_id, hosted=True)
    return jsonify(room=None)


@rooms.post("/join")
def join_room():
    body = json_body()
    address, invite = invite_parts(body.get("invite"))
    network = current_app.extensions["watch_party_network"]
    guest = body.get("guest")
    if not isinstance(guest, str) or not RECONNECT_TOKEN.fullmatch(guest):
        raise RoomError(400, "Reopen the invite to get a new guest credential.")
    status, result = network.join_room(address, {"invite": invite, "guest": guest})
    if status != 200:
        return jsonify(result), status
    room = result.get("room")
    if (
        not isinstance(room, dict) or not isinstance(room.get("id"), str)
        or not ROOM_ID.fullmatch(room["id"]) or not isinstance(room.get("source"), dict)
    ):
        raise RoomError(502, "The host returned invalid room details.")
    room_id = room["id"]
    if video := room["source"].get("torrent_video"):
        manager = current_app.extensions["watch_party_torrents"]
        stream_id = manager.room_stream(room_id, hosted=False)
        if stream_id is None:
            peer_status, source = network.room_torrent(address, {
                "room_id": room_id, "invite": invite, "guest": guest,
            })
            if peer_status != 200:
                return jsonify(source), peer_status
            try:
                expected = TorrentVideo.from_snapshot(video)
            except (KeyError, TypeError, ValueError, OverflowError):
                raise RoomError(502, "The host returned invalid video details.") from None
            stream_id = manager.guest(room_id, guest, source, expected)
        room["torrent_session"] = stream_id
    response = jsonify(result)
    response.set_cookie(
        MEDIA_COOKIE, f"wp1.{address}.{invite}.{guest}", httponly=True, samesite="Strict",
        path=f"/api/rooms/guest/{room_id}/",
    )
    return response


@rooms.post("/peer/join")
def accept_peer() -> Response:
    body = peer_body()
    store = current_app.extensions["watch_party_rooms"]
    return jsonify(room=store.claim(body.get("invite"), body.get("guest")))


@rooms.post("/peer/torrent")
def accept_peer_torrent() -> Response:
    body = peer_body()
    store = current_app.extensions["watch_party_rooms"]
    room_id = store.authorize_torrent_guest(body.get("room_id"), body.get("invite"), body.get("guest"))
    return jsonify(current_app.extensions["watch_party_torrents"].peer_source(room_id))


def peer_body() -> dict:
    network = current_app.extensions["watch_party_network"]
    supplied = request.headers.get("X-Watch-Party-Bridge", "").encode()
    if not secrets.compare_digest(supplied, network.bridge_token.encode()):
        abort(403)
    return json_body(local=False)


def playback_command(body: dict) -> PlaybackCommand:
    try:
        return PlaybackCommand.from_input(body.get("command"))
    except ValueError as error:
        raise RoomError(400, str(error)) from error


@rooms.route("/current/<room_id>/playback", methods=["GET", "POST"])
def host_playback(room_id: str) -> Response:
    command = playback_command(json_body()) if request.method == "POST" else None
    store = current_app.extensions["watch_party_rooms"]
    return jsonify(playback=store.host_playback(room_id, command))


@rooms.post("/playback")
def guest_playback():
    body = json_body()
    address, invite = invite_parts(body.get("invite"))
    payload = {"room_id": body.get("room_id"), "invite": invite, "guest": body.get("guest")}
    if "command" in body:
        playback_command(body)
        payload["command"] = body["command"]
    network = current_app.extensions["watch_party_network"]
    status, result = network.room_playback(address, payload)
    if status in (403, 404):
        current_app.extensions["watch_party_torrents"].end(body.get("room_id"), hosted=False, guest=body.get("guest"))
    return jsonify(result), status


@rooms.post("/peer/playback")
def accept_playback() -> Response:
    body = peer_body()
    command = playback_command(body) if "command" in body else None
    store = current_app.extensions["watch_party_rooms"]
    return jsonify(playback=store.guest_playback(
        body.get("room_id"), body.get("invite"), body.get("guest"), command,
    ))
