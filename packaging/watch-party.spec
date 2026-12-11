import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_delvewheel_libs_directory

root = Path(SPECPATH).parent
backend = root / "backend"
package = backend / "watch_party"
mac = sys.platform == "darwin"
helper = "watch-party-net" if mac else "watch-party-net.exe"
data = [(str(package / "web_dist"), "watch_party/web_dist")]
binaries = [(str(package / "bin" / helper), "watch_party/bin")]
if not mac:
    data, binaries = collect_delvewheel_libs_directory("libtorrent", datas=data, binaries=binaries)

analysis = Analysis(
    [str(root / "packaging" / "entrypoint.py")],
    pathex=[str(backend)],
    binaries=binaries,
    datas=data,
    hiddenimports=["engineio.async_drivers.threading"],
)
archive = PYZ(analysis.pure)
executable = EXE(
    archive,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="Watch Party",
    console=False,
    upx=False,
    target_arch="arm64" if mac else None,
)
collection = COLLECT(
    executable,
    analysis.binaries,
    analysis.datas,
    name="Watch Party",
    upx=False,
)
if mac:
    app = BUNDLE(
        collection,
        name="Watch Party.app",
        bundle_identifier="com.haideraqeeb.axis",
        info_plist={"LSMinimumSystemVersion": "14.0"},
    )
