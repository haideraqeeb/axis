import argparse

from .app import create_app
from .network import NetworkSetup


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local Watch Party app.")
    parser.add_argument("--port", type=int, default=5000, help="Loopback port (default: 5000).")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    network = NetworkSetup(local_port=args.port)
    app = create_app(network)
    try:
        network.restore()
        app.extensions["socketio"].run(
            app,
            host="127.0.0.1",
            port=args.port,
            allow_unsafe_werkzeug=True,
        )
    finally:
        try:
            app.extensions["watch_party_rooms"].close()
            app.extensions["watch_party_torrents"].close()
        finally:
            network.close()


if __name__ == "__main__":
    main()
