import argparse
from contextlib import ExitStack
import logging
from pathlib import Path
import sys
from threading import Thread
import webbrowser

from werkzeug.serving import make_server

from .app import create_app
from .network import NetworkSetup, default_state_dir


HOST = "127.0.0.1"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local Watch Party app.")
    parser.add_argument("--port", type=int, default=5000, help="Loopback port (default: 5000).")
    parser.add_argument("--no-browser", action="store_true", help="Keep the browser closed at startup.")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    packaged = getattr(sys, "frozen", False)
    state_dir = default_state_dir()
    with ExitStack() as resources:
        if packaged:
            log_path = state_dir.parent / "watch-party.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log = resources.enter_context(log_path.open("a", encoding="utf-8", buffering=1))
            # A windowed PyInstaller build has no console streams on Windows.
            if sys.stdout is None:
                sys.stdout = log
            if sys.stderr is None:
                sys.stderr = log
            logging.getLogger("werkzeug").setLevel(logging.WARNING)

        serve(args.port, state_dir, open_browser=packaged and not args.no_browser, packaged=packaged)


def serve(port: int, state_dir: Path, *, open_browser: bool, packaged: bool) -> None:
    network = NetworkSetup(state_dir=state_dir, local_port=port)
    app = create_app(network, settings_dir=state_dir.parent)
    with ExitStack() as resources:
        resources.callback(network.close)
        resources.callback(app.extensions["watch_party_torrents"].close)
        resources.callback(app.extensions["watch_party_rooms"].close)
        try:
            server = make_server(HOST, port, app, threaded=True)
        except SystemExit as error:
            if packaged:
                raise RuntimeError(f"Watch Party could not listen on {HOST}:{port}. Check whether the port is already in use.") from error
            raise
        resources.callback(server.server_close)
        if packaged:
            app.extensions["watch_party_shutdown"] = server.shutdown
        network.restore()
        url = f"http://{HOST}:{port}"
        if open_browser:
            Thread(target=webbrowser.open_new_tab, args=(url,), daemon=True).start()
        if not packaged:
            print(f"Watch Party is listening on {url}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
