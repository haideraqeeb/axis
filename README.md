# Watch Party

Watch Party is a private, two-person cinema that runs locally on both laptops. Bring an MP4, magnet link, or .torrent file and invite one guest. Both viewers can play, pause, seek, and switch shared subtitles in sync.

## Start watching

**Host.** Open Watch Party and choose **Host a room**. If prompted, select **Start setup**, finish signing in with Tailscale in the new tab, and return to Watch Party. Choose a video and select **Create room**. Copy the room invitation, send it to your guest, and select **Open player**.

**Guest.** Open Watch Party, then open the host’s invitation or paste it into **Join a room**. If the invitation has a setup step, accept it first. Select **Connect and join** on your first visit or **Join room** if already connected. The player opens when the room is ready.

The app remembers the connection for next time. **Back to your room** on Home takes you back to an active hosted room or your last guest player.

Select **Fullscreen** in the player to expand the video and keep the playback controls visible. Select **Exit fullscreen** or press Esc to return to the room.

## Run the packaged app

Download the ZIP for your computer from the [latest release](https://github.com/haideraqeeb/axis/releases/latest).

1. Extract the archive for your platform. On Apple silicon macOS, open **Watch Party.app**. On Windows x64, open **Watch Party.exe** from inside the extracted **Watch Party** folder so its support files stay beside it.
2. The app opens your default browser at [http://127.0.0.1:5000](http://127.0.0.1:5000). If the port is occupied, close the app using it and launch Watch Party again.
3. Choose **Host a room** or **Join a room**. Select **Quit app** in the browser when you’re done watching.

The bundles include the runtime and Tailscale helper. macOS builds use ad-hoc signing and Windows builds are unsigned, so the operating system may show a first-launch prompt. The startup log is in `~/Library/Application Support/Watch Party/watch-party.log` on macOS and `%LOCALAPPDATA%\Watch Party\watch-party.log` on Windows.

### Build and verify the archives

These commands are for a build machine. Use the source prerequisites below and a virtual environment with native Python 3.13. On macOS, select the macOS 14 wheel explicitly so newer build hosts package the older-compatible torrent library.

```sh
python -m pip download --only-binary=:all: --no-deps --platform macosx_14_0_arm64 --dest build/package-wheels libtorrent==2.0.15
python -m pip install -e . pyinstaller==6.22.3 build/package-wheels/libtorrent-2.0.15-cp313-cp313-macosx_14_0_arm64.whl
python packaging/build.py
```

On Windows x64, use `python -m pip install -e . pyinstaller==6.22.3` and `python packaging/build.py`.

On GitHub, open the packaging workflow for your platform, select **Run workflow** on `main`, then download the ZIP from **Artifacts** when the run finishes. [Package macOS arm64](https://github.com/haideraqeeb/axis/actions/workflows/package-macos.yml) · [Package Windows x64](https://github.com/haideraqeeb/axis/actions/workflows/package-windows.yml)

The builder runs the source tests, freezes the app, then tests the extracted archive with an empty runtime `PATH` and a fresh local profile. Finished archives and SHA-256 checksums go in `dist/`.

### Publish a release

Set the version in `pyproject.toml` and push the commit to `main`. Push a matching tag such as `v0.1.0`. The release workflow builds and verifies both packages, then publishes the ZIPs, checksums, and setup instructions together. [Release workflow](https://github.com/haideraqeeb/axis/actions/workflows/release.yml)

## Build and run from source

Use Python 3.13, Node.js 22.12 or newer, and Go 1.27.4 or newer. Node.js and Go are build-time tools. Build the frontend and Watch Party helper on both laptops. **Switch private network** requires helper version 0.6.0 or newer. The app starts the helper on demand and reconnects using the saved sign-in.

### macOS 14+ on Apple silicon

Run from the project root.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -e .
npm --prefix frontend ci
npm --prefix frontend run build
mkdir -p backend/watch_party/bin
CGO_ENABLED=0 go -C network-helper build -trimpath -o ../backend/watch_party/bin/watch-party-net .
.venv/bin/python -m watch_party
```

### Windows 11 x64

Run from the project root in PowerShell.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
npm --prefix frontend ci
npm --prefix frontend run build
New-Item -ItemType Directory -Force backend/watch_party/bin | Out-Null
$env:CGO_ENABLED = '0'
go -C network-helper build -trimpath -o ../backend/watch_party/bin/watch-party-net.exe .
.\.venv\Scripts\python.exe -m watch_party
```

On either platform, open [http://127.0.0.1:5000](http://127.0.0.1:5000). The local server returns readiness at `/api/health` and the current setup state at `/api/network`. Pass `--port 5001` to avoid a port conflict. For two instances on one laptop, set a different `WATCH_PARTY_STATE_DIR` for each so each has its own Tailscale identity.

For frontend development with hot reload, leave Flask on port 5000 and run `npm --prefix frontend run dev` in another terminal. Vite proxies API and Socket.IO traffic to Flask.

## Invite a guest for the first time

1. After creating a room, open **First time watching with this guest?** and select **Open Tailscale Users** on the host laptop.
2. In Tailscale, choose **Invite external users → Copy invite link → Member → Generate & copy invite link**. Return to Watch Party and paste it under **One-time Tailscale invitation**. Select **Copy invite with setup** and send that single link.
3. The guest opens the Watch Party invitation and selects **Accept setup invite**. They use their own account, return to Watch Party, and select **Connect and join**. If Tailscale offers a choice of networks, they choose the one named in the invitation.

If the guest sees **This computer needs approval**, the network owner can approve their Watch Party device in Tailscale. Watch Party continues automatically after approval. If a guest signed into the wrong network, they can select **Switch private network** and sign in again. [Tailscale invitation help](https://tailscale.com/docs/features/sharing/how-to/invite-any-user) · [Device approvals](https://console.tailscale.com/admin/machines)

## Host and join a private room

1. On the host, open **Host a room**, choose an MP4 or [prepare a torrent](#stream-a-torrent), then select **Create room**.
2. Select **Copy room invite** for a returning guest, or [include first-time setup](#invite-a-guest-for-the-first-time). If opening the link takes the guest to a different browser, they can paste it into **Join a room** in their open Watch Party tab.
3. The first guest claims the seat. Refreshing the same tab reuses the guest credential. The host can select **End room** to release the seat and invalidate the invite.

Keep the host app running for the room to stay open. If your tailnet uses custom access rules, allow the guest's Watch Party node to reach the host's Watch Party node on TCP port 38771.

## Watch the same local MP4

1. Put a copy of the same browser-compatible MP4 on each laptop. The filenames can differ.
2. Start the room with **Local video → We both have a copy**. The host selects **Open player** and uses the file selected for the room. The guest joins and chooses their copy.
3. Either viewer can select **Play** or **Pause**, or move the position slider and select **Seek**. If your browser asks, select **Enable playback** to start your own player.

Each player reads its own file from disk. The room shares the file fingerprint, duration, and playback state. A late viewer joins at the current position, and a buffered player catches up when it is ready. After a browser refresh, select the MP4 again. The host's app keeps the room and the room position while it is running.

## Stream an MP4 to your guest

1. Choose **Local video → Stream to my guest**, pick an MP4, and select **Create room**. The local copy needs free temporary disk space roughly equal to the file size.
2. When the copy finishes, send the invite and select **Open player**. The guest’s player opens when they join. Either viewer can play, pause, or seek. Refreshing the same tab resumes the stream without picking the file again.
3. Keep the host app running. **End room** releases the temporary copy and revokes new stream requests.

The original MP4 is streamed through the private Tailscale room connection. Both browsers need to support its codecs. For 4K, try a short sample across the actual connection and check startup and buffering before watching the full film.

## Share subtitles

In the player, the host can use **Upload subtitles** to choose an SRT or WebVTT file up to 512 KiB. To search online, open **Settings → SubDL subtitles** and save [your SubDL API key](https://subdl.com/panel/api) once on this computer. Then open **Find subtitles on SubDL** in the player. The movie’s filename is filled in automatically. You can also search by movie title or IMDb ID. Choose a language, select **Search**, then choose a release and select **Add subtitle**.

The new track is selected for both viewers. Either person can switch tracks or select **Off** under **Subtitles for both viewers**. The selection survives a seek and a browser refresh while the room is open.

## Stream a torrent

1. On the host, select **Magnet link** or **Torrent file** and choose **Check torrent**. Uploads accept .torrent files up to 4 MiB. If there is more than one MP4, choose the video and select **Check selected video**.
2. When the video check finishes, select **Create room** and share the invite. The guest opens the invite and selects **Join room**. They can start fetching the same file right away without opening the magnet or .torrent themselves.
3. On the host, select **Open player**. Use **Play**, **Pause**, and **Seek** as you would for a local MP4. If the browser requires a gesture, select **Enable playback**.

Each laptop downloads from BitTorrent peers and plays verified bytes from its own temporary cache. Tailscale carries the torrent metadata and playback commands. Use an MP4 that both browsers support, such as H.264 with AAC audio. The player shows when it is waiting for peers or buffering after a seek. A refresh in the same tab reuses the guest seat and local download while the app is running.

To test torrent playback from source, run `python -m unittest discover -s tests -v` from the project's Python environment. The integration tests seed their own data over localhost.

## Photography credits

The app bundles a 3840-pixel-wide theater photo and smaller copies of the source-card photos so Home can load its artwork locally.

- Theater, CC0. [Felix Mooneeram](https://commons.wikimedia.org/wiki/File:Disused_Cinema_(Unsplash).jpg)
- Camera, Unsplash License. [RetroSupply](https://unsplash.com/photos/close-up-photography-of-an-old-film-camera-LUDk8uFb7gE)
- Night road, Unsplash License. [Tudor Croitoru](https://unsplash.com/photos/streetlights-illuminate-a-foggy-wet-road-at-night-R9wiKs0USP8)
- Mountains, Unsplash License. [Marek Piwnicki](https://unsplash.com/photos/a-view-of-a-mountain-range-at-night-with-stars-in-the-sky-o6AzV6ZstPo)
