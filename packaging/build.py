import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tomllib


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


def run(*args: str | Path, **kwargs) -> None:
    subprocess.run(args, cwd=ROOT, check=True, **kwargs)


def main() -> None:
    machine = platform.machine().lower()
    mac = sys.platform == "darwin" and machine == "arm64"
    windows = sys.platform == "win32" and machine in {"amd64", "x86_64"}
    if not (mac or windows) or sys.version_info[:2] != (3, 13):
        raise SystemExit("Build on Apple silicon macOS or Windows x64 with native CPython 3.13.")

    with (ROOT / "pyproject.toml").open("rb") as config:
        version = tomllib.load(config)["project"]["version"]
    target = "macos-arm64" if mac else "windows-x64"
    helper = "watch-party-net" if mac else "watch-party-net.exe"
    helper_dir = ROOT / "backend" / "watch_party" / "bin"
    output = DIST / target
    archive = DIST / f"WatchParty-{version}-{target}"

    npm = "npm.cmd" if windows else "npm"
    run(npm, "--prefix", "frontend", "ci", "--no-audit", "--no-fund")
    run(npm, "--prefix", "frontend", "run", "build")
    helper_dir.mkdir(parents=True, exist_ok=True)
    run(
        "go", "-C", "network-helper", "build", "-mod=readonly", "-trimpath",
        "-o", helper_dir / helper, ".",
        env={**os.environ, "CGO_ENABLED": "0"},
    )
    run(sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v")
    run(
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--workpath", ROOT / "build" / "pyinstaller" / target,
        "--distpath", output, ROOT / "packaging" / "watch-party.spec",
    )

    zip_path = DIST / f"{archive.name}.zip"
    if mac:
        zip_path.unlink(missing_ok=True)
        run("/usr/bin/ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", output / "Watch Party.app", zip_path)
    else:
        shutil.make_archive(str(archive), "zip", output, "Watch Party")
    run(sys.executable, ROOT / "packaging" / "smoke.py", zip_path)
    with zip_path.open("rb") as bundle:
        digest = hashlib.file_digest(bundle, "sha256").hexdigest()
    zip_path.with_name(zip_path.name + ".sha256").write_text(f"{digest}  {zip_path.name}\n", encoding="ascii")
    print(f"{zip_path.name}  SHA-256 {digest}", flush=True)


if __name__ == "__main__":
    main()
