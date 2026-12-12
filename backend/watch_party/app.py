from pathlib import Path

from flask import Flask, Response
from flask_socketio import SocketIO

from .api import api
from .network import NetworkSetup, default_state_dir
from .rooms.media import media
from .rooms.routes import rooms
from .rooms.state import RoomStore
from .subtitles.credentials import SubdlCredentials
from .torrents.manager import TorrentManager
from .torrents.routes import torrents


def create_app(
    network: NetworkSetup | None = None, torrent_manager: TorrentManager | None = None,
    *, settings_dir: Path | None = None,
) -> Flask:
    web_dist = Path(__file__).with_name("web_dist")
    app = Flask(__name__, static_folder=web_dist, static_url_path="")
    app.config["TRUSTED_HOSTS"] = ["127.0.0.1", "localhost"]
    app.extensions["watch_party_network"] = network if network is not None else NetworkSetup()
    app.extensions["watch_party_rooms"] = RoomStore()
    app.extensions["watch_party_subdl"] = SubdlCredentials(settings_dir or default_state_dir().parent)
    app.extensions["watch_party_torrents"] = torrent_manager if torrent_manager is not None else TorrentManager()
    app.register_blueprint(api)
    app.register_blueprint(rooms)
    app.register_blueprint(media)
    app.register_blueprint(torrents)
    SocketIO(app, async_mode="threading")

    @app.get("/")
    def index() -> Response:
        if not (web_dist / "index.html").is_file():
            return Response(
                "Build the frontend with npm ci and npm run build in frontend/.",
                status=503,
                mimetype="text/plain",
            )
        return app.send_static_file("index.html")

    return app
