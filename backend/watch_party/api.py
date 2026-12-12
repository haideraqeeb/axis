from flask import Blueprint, Response, abort, current_app, jsonify, request

from .rooms.routes import json_body, room_error
from .rooms.state import RoomError
from .subtitles.subdl import SubdlError

api = Blueprint("api", __name__, url_prefix="/api")
api.register_error_handler(RoomError, room_error)
api.register_error_handler(SubdlError, room_error)


@api.get("/health")
def health() -> dict[str, str | bool]:
    result: dict[str, str | bool] = {"status": "ok"}
    if "watch_party_shutdown" in current_app.extensions:
        result["can_quit"] = True
    return result


@api.post("/app/quit")
def quit_app() -> Response:
    shutdown = current_app.extensions.get("watch_party_shutdown")
    if shutdown is None:
        abort(404)
    if not request.is_json or request.headers.get("Origin") != request.host_url.rstrip("/"):
        abort(403)
    response = jsonify(status="quitting")
    response.call_on_close(shutdown)
    return response


@api.route("/settings/subdl", methods=["GET", "PUT", "DELETE"])
def subdl_settings():
    credentials = current_app.extensions["watch_party_subdl"]
    if request.method == "PUT":
        credentials.save(json_body().get("api_key"))
        configured = True
    elif request.method == "DELETE":
        json_body()
        credentials.remove()
        configured = False
    else:
        configured = credentials.read() is not None
    return jsonify(configured=configured), 200, {"Cache-Control": "no-store"}


@api.get("/network")
def network() -> Response:
    setup = current_app.extensions["watch_party_network"]
    response = jsonify(setup.status())
    response.headers["Cache-Control"] = "no-store"
    return response


@api.post("/network/connect")
def connect_network() -> Response:
    # Start setup only from the local app, rather than from a cross-origin form.
    origin = request.headers.get("Origin")
    if not request.is_json or (origin is not None and origin != request.host_url.rstrip("/")):
        abort(403)
    current_app.extensions["watch_party_network"].start(open_sign_in=True)
    return network()


@api.post("/network/switch")
def switch_network():
    if not request.is_json or request.headers.get("Origin") != request.host_url.rstrip("/"):
        abort(403)
    if current_app.extensions["watch_party_rooms"].active(None):
        return jsonify(error="End your hosted room before switching networks."), 409
    try:
        current_app.extensions["watch_party_network"].switch_network()
    except RoomError as error:
        return jsonify(error=str(error)), error.status
    return network()
