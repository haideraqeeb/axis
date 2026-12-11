# Watch Party implementation roadmap

The scaffold contains the local UI, Flask and Socket.IO server, status endpoints, module boundaries, and Go helper entry point. Complete the following milestones in order. The first release targets Apple silicon on macOS 14+ and x64 on Windows 11. The app runs on both laptops using Tailscale Personal and their existing internet connections.

## 1. In-app Tailscale setup

The Go helper embeds Tailscale through `tsnet`. The local backend launches it, tracks sign-in and device approval, and restores the saved identity on restart. The Network Setup screen opens the official browser sign-in and guides both users into the same Personal tailnet. See [README.md](README.md) for the build and sign-in steps.

**Done when** two fresh installs on different networks can sign in, see a connected state, and reconnect after a restart without installing the standalone Tailscale client.

## 2. Private rooms

The host selects a source and shares a link that opens the guest's local app. Room requests travel over Tailscale, and the host keeps room state in memory. The first guest reserves the seat until the host ends the room. The guest's tab retains its reconnect credential on refresh. See [README.md](README.md) for the host and join steps.

**Done when** a guest joins from an invite, a third participant is declined, and refreshing the guest browser preserves room membership.

## 3. Playback sync with a local MP4

Both viewers can open the same browser-compatible MP4 on their own device. The host maintains a versioned playback snapshot with the position, timestamp, and play or pause state. Either viewer can play, pause, or seek. A late join or reconnect reads the latest snapshot, and a browser that buffers catches up when it can play again. After a browser refresh, the viewer reselects their copy. See [README.md](README.md#watch-the-same-local-mp4).

**Done when** either viewer can control playback, and both players converge after a seek, refresh, or brief buffering event.

## 4. Ordinary BitTorrent streaming

Watch Party uses Python 3.13 bindings for `libtorrent` 2.0.15. The host submits a magnet or `.torrent` file, selects an MP4, and checks its duration before opening the room. Each device fetches the same file independently. The local stream serves verified byte ranges and reprioritizes pieces after a seek. See [README.md](README.md#stream-a-torrent) for the flow.

**Done when** an authorized, well-seeded test torrent plays before the download finishes and both viewers can seek to a new part of the file. A torrent with no reachable seeders shows a waiting state.

## 5. Private film sharing and subtitles

The host can stream a seekable MP4 through the private Tailscale room bridge or continue using a local copy on each laptop. Hosts can add SRT and WebVTT tracks, and either viewer can choose the shared track or turn subtitles off. See [README.md](README.md#stream-an-mp4-to-your-guest) for the flow.

**Done when** a partner can play a film available only on the host, both players show the same selected captions after a seek, and a 4K MP4 has been tried over the actual connection with startup and buffering observed.

## 6. Package and verify both platforms

Build a PyInstaller bundle on each target OS containing the Python runtime, built frontend, and matching Go helper. Keep application state outside the install directory. Verify the first-run flow on a Mac and Windows PC on different networks.

**Done when** both packaged builds complete sign-in, invitation, playback, seeking, subtitle changes, and reconnect. Check error states for an invalid invite, a full room, missing torrent seeders, and an interrupted connection.

### Two-network test

1. Extract both packages and launch them on separate internet connections. Sign in to the same tailnet, quit the apps, and reopen them. Confirm both restore their connection.
2. Host a room on the Mac with the same MP4 on both devices. Share the invite and open the player on Windows. Play, pause, and seek from each laptop. Try an invalid invite and try the valid invite in a fresh browser session after the guest has joined.
3. Host a new room with **Stream to my guest** and open the video on Windows. Add SRT and WebVTT tracks, switch tracks, and seek. Refresh the guest tab, then briefly disconnect and restore the guest's network. Check that the guest catches up and still has the selected subtitles.
4. Repeat playback with a well-seeded, authorized torrent. Try the magnet and the torrent file, then try one without available seeds and check the waiting state.
5. Stream a short 4K MP4 from the host. Record time to first picture and whether playback buffers on this connection.
