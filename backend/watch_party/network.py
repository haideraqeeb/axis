import json
import os
import secrets
import subprocess
import sys
import webbrowser
from http.client import HTTPConnection, HTTPException, HTTPResponse
from pathlib import Path
from threading import Lock, Thread
from urllib.parse import urlsplit

from .rooms.state import RoomError
from .torrents.source import METADATA_RESPONSE_LIMIT


def default_state_dir() -> Path:
    override = os.environ.get("WATCH_PARTY_STATE_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        local_data = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        return Path(local_data) / "Watch Party" / "tailscale"
    return Path.home() / "Library" / "Application Support" / "Watch Party" / "tailscale"


class NetworkSetup:
    """Keeps one embedded Tailscale process alive for the local app."""

    def __init__(
        self, helper: Path | None = None, state_dir: Path | None = None, *, local_port: int = 5000
    ):
        executable = "watch-party-net.exe" if sys.platform == "win32" else "watch-party-net"
        self._helper = helper or Path(__file__).with_name("bin") / executable
        self._state_dir = state_dir or default_state_dir()
        self._local_port = local_port
        self.bridge_token = secrets.token_urlsafe(32)
        self._lock = Lock()
        self._process: subprocess.Popen[str] | None = None
        self._status: dict[str, str | int | bool] = {"state": "disconnected"}
        self._open_sign_in = False

    def status(self) -> dict[str, str | int | bool]:
        with self._lock:
            return {
                "provider": "tailscale",
                "setup_available": self._helper.is_file(),
                **{key: value for key, value in self._status.items()
                   if key not in ("room_ip", "room_proxy_port")},
            }

    def room_address(self) -> str | None:
        with self._lock:
            if self._status["state"] == "connected" and isinstance(address := self._status.get("room_ip"), str):
                return address
            return None

    def join_room(self, address: str, payload: dict) -> tuple[int, dict]:
        return self._room_request("/join", address, payload)

    def room_playback(self, address: str, payload: dict) -> tuple[int, dict]:
        return self._room_request("/playback", address, payload)

    def room_torrent(self, address: str, payload: dict) -> tuple[int, dict]:
        return self._room_request("/torrent", address, payload, limit=METADATA_RESPONSE_LIMIT)

    def _room_request(self, path: str, address: str, payload: dict, *, limit: int = 8192) -> tuple[int, dict]:
        connection = self._room_connection()
        try:
            connection.request("POST", path, json.dumps(payload), self._room_headers(address))
            response = connection.getresponse()
            raw = response.read(limit + 1)
            if len(raw) > limit:
                raise ValueError("Room response exceeded its limit.")
            result = json.loads(raw)
            if response.status in (200, 400, 403, 404, 409, 502) and isinstance(result, dict):
                return response.status, result
        except (OSError, HTTPException, ValueError):
            pass
        finally:
            connection.close()
        raise RoomError(502, "Could not reach the host. Check that both apps are connected to the same tailnet.")

    def open_room_media(
        self, address: str, payload: dict, *, method: str, byte_range: str | None,
    ) -> tuple[HTTPConnection, HTTPResponse]:
        connection = self._room_connection()
        headers = self._room_headers(address)
        if byte_range is not None:
            if len(byte_range) > 128:
                connection.close()
                raise RoomError(400, "The requested playback range is invalid.")
            headers["Range"] = byte_range
        path = "/subtitle" if "track_id" in payload else "/video"
        try:
            connection.request("HEAD" if method == "HEAD" else "POST", path, json.dumps(payload), headers)
            return connection, connection.getresponse()
        except (OSError, HTTPException, ValueError):
            connection.close()
            raise RoomError(502, "Could not load the host’s media. Check that both apps are connected.") from None

    def _room_connection(self) -> HTTPConnection:
        with self._lock:
            port = self._status.get("room_proxy_port")
            if self._status["state"] != "connected" or not isinstance(port, int):
                raise RoomError(503, "Connect to Tailscale to reach the host.")

        return HTTPConnection("127.0.0.1", port, timeout=10)

    def _room_headers(self, address: str) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "X-Watch-Party-Bridge": self.bridge_token,
            "X-Watch-Party-Host": address,
        }

    def restore(self) -> None:
        if (self._state_dir / "tailscaled.state").is_file():
            self.start()

    def start(self, *, open_sign_in: bool = False) -> None:
        with self._lock:
            if self._process is not None or not self._helper.is_file():
                return

            # An existing system Tailscale configuration should not select our account.
            auth_settings = {
                "TS_AUTHKEY", "TS_AUTH_KEY", "TS_CLIENT_SECRET", "TS_CLIENT_ID",
                "TS_ID_TOKEN", "TS_AUDIENCE", "TSNET_FORCE_LOGIN",
            }
            env = {key: value for key, value in os.environ.items() if key.upper() not in auth_settings}
            env.update(
                WATCH_PARTY_ROOM_BACKEND_PORT=str(self._local_port),
                WATCH_PARTY_ROOM_BRIDGE_TOKEN=self.bridge_token,
            )
            try:
                process = subprocess.Popen(
                    [str(self._helper), "--state-dir", str(self._state_dir)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    encoding="utf-8",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    env=env,
                )
            except OSError:
                self._status = {
                    "state": "error",
                    "message": "Watch Party could not launch the bundled Tailscale helper.",
                }
                return

            self._process = process
            self._status = {"state": "connecting"}
            self._open_sign_in = open_sign_in
            Thread(target=self._read_status, args=(process,), daemon=True).start()

    def switch_network(self) -> None:
        with self._lock:
            process = self._process
            if process is None or not self._status.get("can_switch_network"):
                raise RoomError(409, "This connection cannot be switched right now.")
            assert process.stdin is not None
            try:
                process.stdin.write("switch-network\n")
                process.stdin.flush()
            except (OSError, ValueError):
                raise RoomError(503, "Could not start a new sign-in. Try again.") from None
            self._open_sign_in = True
            self._status = {"state": "connecting"}

    def close(self) -> None:
        with self._lock:
            process = self._process
            self._process = None
            self._status = {"state": "disconnected"}
            if process is not None:
                assert process.stdin is not None
                process.stdin.close()
        if process is not None:
            _wait_for_exit(process)

    def _read_status(self, process: subprocess.Popen[str]) -> None:
        assert process.stdout is not None
        assert process.stdin is not None
        try:
            with process.stdout as stream:
                for line in stream:
                    status = _parse_status(line)
                    auth_url = status.get("auth_url")
                    with self._lock:
                        if self._process is not process:
                            return
                        self._status = status
                        open_sign_in = self._open_sign_in and isinstance(auth_url, str)
                        if open_sign_in:
                            self._open_sign_in = False
                    if open_sign_in:
                        Thread(target=_open_sign_in_page, args=(auth_url,), daemon=True).start()
        except (OSError, ValueError):
            # An incompatible or interrupted helper is reported below.
            pass
        finally:
            with self._lock:
                if self._process is process:
                    process.stdin.close()
            _wait_for_exit(process)
            with self._lock:
                if self._process is process:
                    self._process = None
                    if self._status["state"] != "error":
                        self._status = {
                            "state": "error",
                            "message": "The Tailscale helper stopped. Try connecting again.",
                        }


def _parse_status(line: str) -> dict[str, str | int | bool]:
    event = json.loads(line)
    if not isinstance(event, dict):
        raise ValueError("Expected a Tailscale status object")
    state = event.get("state")
    if state not in ("connecting", "waiting_for_sign_in", "waiting_for_approval", "connected", "error"):
        raise ValueError("Unknown Tailscale state")

    status: dict[str, str | int | bool] = {"state": state}
    if state == "waiting_for_sign_in":
        auth_url = event.get("auth_url")
        if not isinstance(auth_url, str):
            raise ValueError("Missing Tailscale sign-in URL")
        parsed = urlsplit(auth_url)
        if parsed.scheme != "https" or parsed.netloc != "login.tailscale.com":
            raise ValueError("Unexpected Tailscale sign-in URL")
        status["auth_url"] = auth_url
    for field in ("tailnet", "message"):
        if isinstance(event.get(field), str):
            status[field] = event[field]
    if state == "connected":
        address, port = event.get("room_ip"), event.get("room_proxy_port")
        if isinstance(address, str) and type(port) is int and 1 <= port <= 65535:
            status.update(room_ip=address, room_proxy_port=port)
            if event.get("can_switch_network") is True:
                status["can_switch_network"] = True
        else:
            status["message"] = "Rebuild the bundled Tailscale helper to use watch rooms."
    return status


def _open_sign_in_page(url: str) -> None:
    try:
        webbrowser.open_new_tab(url)
    except (webbrowser.Error, OSError):
        # The network screen also exposes the sign-in link.
        pass


def _wait_for_exit(process: subprocess.Popen[str]) -> None:
    try:
        process.wait(timeout=6)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
