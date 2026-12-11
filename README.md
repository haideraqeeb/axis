# Watch Party

A two-person watch party that runs locally on each laptop. The **Network Setup** screen connects through a bundled Tailscale helper. Each room has a host and one guest. See [ROADMAP.md](ROADMAP.md) for playback and streaming milestones.

## Build and run from source

Use Python 3.13, Node.js 22.12 or newer, and Go 1.27.4 or newer. Node.js and Go are build-time tools. Rebuild the frontend and Watch Party helper (version 0.5.0 or newer) on both laptops for shared MP4 and subtitles. Reinstall the local Python package to pick up the subtitle parser. The app starts the helper when you connect or restore a saved connection. You can run the local screens before signing in.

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

## Connect both laptops

1. On the host laptop, select **Network Setup → Connect with Tailscale**. Complete sign-in in the browser that opens. If needed, select **Open Tailscale sign-in** in the app.
2. The host invites their partner as a member from the [Tailscale Users page](https://login.tailscale.com/admin/users). The partner accepts the invitation in their browser.
3. On the second laptop, launch Watch Party and connect from **Network Setup**. Sign in with the invited account and choose the host’s tailnet if prompted. If the tailnet requires device approval, the owner approves the device from the [Machines page](https://login.tailscale.com/admin/machines).
4. Confirm **Connected** and the same tailnet name on both laptops. Restart Watch Party to check that the connection is restored using the saved identity.

The helper keeps its identity in `~/Library/Application Support/Watch Party/tailscale` on macOS and `%LOCALAPPDATA%\Watch Party\tailscale` on Windows. The two users can use [Tailscale Personal](https://tailscale.com/pricing) for the shared tailnet.

## Host and join a private room

1. On the host, open **Host a room**, choose an MP4 or [prepare a torrent](#stream-a-torrent), then select **Create room**.
2. Select **Copy invite** and share the link with your guest. With the local app running on port 5000, the guest can open the link and select **Join room**. If they use a different port or browser, they can paste the link into that app's **Join a room** screen.
3. The first guest claims the seat. Refreshing the same tab reuses the guest credential. The host can select **End room** to release the seat and invalidate the invite.

Keep the host app running for the room to stay open. If your tailnet uses custom access rules, allow the guest's Watch Party node to reach the host's Watch Party node on TCP port 38771.

## Watch the same local MP4

1. Put a copy of the same browser-compatible MP4 on each laptop. The filenames can differ.
2. Start the room with **Local video → We both have a copy**. After joining, both viewers select **Open player**. The host's player uses the file selected for the room. The guest chooses their copy.
3. Either viewer can select **Play** or **Pause**, or move the position slider and select **Seek**. If your browser asks, select **Enable playback** to start your own player.

Each player reads its own file from disk. The room shares the file fingerprint, duration, and playback state. A late viewer joins at the current position, and a buffered player catches up when it is ready. After a browser refresh, select the MP4 again. The host's app keeps the room and the room position while it is running.

## Stream an MP4 to your guest

1. Choose **Local video → Stream to my guest**, pick an MP4, and select **Create room**. The local copy needs free temporary disk space roughly equal to the file size.
2. When the copy finishes, send the usual invite. The guest joins and selects **Open player**. Either viewer can play, pause, or seek. Refreshing the same tab resumes the stream without picking the file again.
3. Keep the host app running. **End room** releases the temporary copy and revokes new stream requests.

The original MP4 is streamed through the private Tailscale room connection. Both browsers need to support its codecs. For 4K, try a short sample across the actual connection and check startup and buffering before watching the full film.

## Share subtitles

In the player, the host selects **Add subtitles** and chooses an SRT or WebVTT file up to 512 KiB. SRT is converted to WebVTT. The new track is selected for both viewers. Either person can switch tracks or select **Off** under **Subtitles for both viewers**. The selection survives a seek and a browser refresh while the room is open.

## Stream a torrent

1. On the host, select **Magnet link** or **Torrent file** and choose **Check torrent**. Uploads accept .torrent files up to 4 MiB. If there is more than one MP4, choose the video and select **Check selected video**.
2. When the video check finishes, select **Create room** and share the invite. The guest opens the invite and selects **Join room**. They can start fetching the same file right away without opening the magnet or .torrent themselves.
3. Both viewers select **Open player**. Use **Play**, **Pause**, and **Seek** as you would for a local MP4. If the browser requires a gesture, select **Enable playback**.

Each laptop downloads from BitTorrent peers and plays verified bytes from its own temporary cache. Tailscale carries the torrent metadata and playback commands. Use an MP4 that both browsers support, such as H.264 with AAC audio. The player shows when it is waiting for peers or buffering after a seek. A refresh in the same tab reuses the guest seat and local download while the app is running.

To test torrent playback from source, run `python -m unittest discover -s tests -v` from the project's Python environment. The integration tests seed their own data over localhost.
