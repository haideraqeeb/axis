import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


urlopen = build_opener(ProxyHandler({})).open


def extract(archive: Path, destination: Path) -> tuple[Path, Path]:
    if sys.platform == "darwin":
        subprocess.run(["/usr/bin/ditto", "-x", "-k", archive, destination], check=True)
        app = destination / "Watch Party.app"
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", app], check=True)
        for binary in app.rglob("*"):
            if binary.is_symlink() or not binary.is_file():
                continue
            with binary.open("rb") as stream:
                # The bundle is thin ARM64. A little-endian 64-bit Mach-O starts with this magic.
                if stream.read(4) != bytes.fromhex("cffaedfe"):
                    continue
            report = subprocess.check_output(["/usr/bin/otool", "-l", binary], text=True)
            minimum = re.search(r"\bminos\s+(\d+\.\d+)", report)
            if minimum is None or tuple(map(int, minimum[1].split("."))) > (14, 0):
                raise RuntimeError(f"macOS 14 deployment target could not be verified for {binary.name}")
        contents = app / "Contents"
        return contents / "MacOS" / "Watch Party", contents / "Frameworks" / "watch_party" / "bin" / "watch-party-net"

    shutil.unpack_archive(archive, destination)
    app = destination / "Watch Party"
    return app / "Watch Party.exe", app / "_internal" / "watch_party" / "bin" / "watch-party-net.exe"


def wait_for_start(origin: str, process: subprocess.Popen) -> None:
    deadline = time.monotonic() + 30
    last_error = None
    while time.monotonic() < deadline and process.poll() is None:
        try:
            with urlopen(origin + "/api/health", timeout=1) as response:
                assert json.load(response) == {"status": "ok", "can_quit": True}
            return
        except URLError as error:
            last_error = error
            time.sleep(0.2)
    raise RuntimeError(f"The packaged app did not answer at {origin} (exit status {process.poll()}).") from last_error


def smoke(archive: Path, directory: Path) -> None:
    executable, helper = extract(archive, directory)
    env = os.environ.copy()
    env.update(PATH="", WATCH_PARTY_STATE_DIR=str(directory / "profile" / "tailscale"))
    output = subprocess.check_output([helper, "--version"], cwd=directory, env=env, text=True)
    assert re.fullmatch(r"\d+\.\d+\.\d+", output.strip()), output
    assert tuple(int(part) for part in output.strip().split(".")) >= (0, 5, 0), output

    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    with subprocess.Popen([executable, "--port", str(port), "--no-browser"], cwd=directory, env=env) as process:
        try:
            wait_for_start(origin, process)
            with urlopen(origin + "/api/network", timeout=3) as response:
                network = json.load(response)
                assert network["setup_available"] and network["state"] == "disconnected"
            with urlopen(origin, timeout=3) as response:
                html = response.read().decode()
            asset = re.search(r'src="(/assets/[^"]+\.js)"', html)
            assert asset is not None and "<title>Watch Party</title>" in html
            with urlopen(origin + asset[1], timeout=3) as response:
                assert response.read(1)
            with urlopen(origin + "/socket.io/?EIO=4&transport=polling", timeout=3) as response:
                assert response.read(1) == b"0"

            def quit_request(page_origin: str) -> Request:
                return Request(
                    origin + "/api/app/quit", data=b"{}",
                    headers={"Origin": page_origin, "Content-Type": "application/json"},
                )

            try:
                with urlopen(quit_request("http://localhost:9000"), timeout=3):
                    raise AssertionError("The app accepted a quit request from a different origin.")
            except HTTPError as error:
                assert error.code == 403
            with urlopen(quit_request(origin), timeout=3) as response:
                assert json.load(response) == {"status": "quitting"}
            assert process.wait(timeout=15) == 0
        except Exception:
            log = directory / "profile" / "watch-party.log"
            if log.is_file():
                print(log.read_text(encoding="utf-8", errors="replace")[-4000:], file=sys.stderr)
            raise
        finally:
            if process.poll() is None:
                process.kill()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="watch-party-package-") as temporary:
        smoke(Path(sys.argv[1]).resolve(), Path(temporary))
    print("Packaged startup, assets, Socket.IO, helper, and shutdown passed.")
