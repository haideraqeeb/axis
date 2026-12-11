from flask import Blueprint, Response, abort, current_app, jsonify, request

api = Blueprint("api", __name__, url_prefix="/api")


@api.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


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
