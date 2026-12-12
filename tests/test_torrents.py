import io
import random
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

import libtorrent as lt

from test_playback import LoopbackNetwork
from watch_party.app import create_app
from watch_party.torrents.manager import TorrentManager
from watch_party.torrents.routes import byte_range


class TorrentNetwork(LoopbackNetwork):
    def room_torrent(self, address, payload):
        return self._forward("torrent", payload)


class TorrentRangeTests(unittest.TestCase):
    def test_single_byte_ranges(self):
        for header, expected in (
            ("bytes=0-0", (0, 1)),
            ("bytes=8-", (8, 10)),
            ("bytes=8-200", (8, 10)),
            ("bytes=-3", (7, 10)),
            ("bytes=-99", (0, 10)),
            ("bytes=-0", None),
            ("bytes=10-", None),
            ("bytes=5-4", None),
            ("bytes=0-1,3-4", None),
        ):
            with self.subTest(header=header):
                self.assertEqual(byte_range(header, 10), expected)


class TorrentRoomTests(unittest.TestCase):
    def setUp(self):
        self.settings = {
            "listen_interfaces": "127.0.0.1:0",
            "enable_dht": False, "enable_lsd": False, "enable_upnp": False, "enable_natpmp": False,
            "allow_multiple_connections_per_ip": True,
        }
        self.disk = TemporaryDirectory()
        self.addCleanup(self.disk.cleanup)
        self.seed = lt.session(self.settings)
        self.addCleanup(self.release_seed)
        if not self.seed.listen_port():
            self.skipTest("This test needs loopback BitTorrent sockets.")

        local_peers = self.seed.get_peer_class(lt.session.local_peer_class_id)
        local_peers["upload_limit"] = 768 * 1024
        self.seed.set_peer_class(lt.session.local_peer_class_id, local_peers)

        root = Path(self.disk.name)
        rng = random.Random(2026)
        self.data = rng.randbytes(8 * 1024 * 1024)
        files = {
            "test-video/other/film.mp4": b"X" * 100_000,
            "test-video/selected/film.mp4": self.data,
        }
        storage = lt.file_storage()
        for name, payload in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
            storage.add_file(name, len(payload))
        builder = lt.create_torrent(storage, 64 * 1024, lt.create_torrent.v1_only)
        builder.set_comment("loopback metadata test " * 500)
        lt.set_piece_hashes(builder, str(root))
        self.metainfo = lt.bencode(builder.generate())
        info = lt.torrent_info(self.metainfo)
        self.magnet = lt.make_magnet_uri(info)
        params = lt.load_torrent_buffer(self.metainfo)
        params.save_path = str(root)
        params.flags |= lt.torrent_flags.seed_mode
        params.flags &= ~(lt.torrent_flags.auto_managed | lt.torrent_flags.paused)
        self.seeder = self.seed.add_torrent(params)
        self.seeder.set_upload_limit(768 * 1024)

        self.host_manager = TorrentManager(self.settings)
        self.guest_manager = TorrentManager(self.settings)
        self.addCleanup(self.host_manager.close)
        self.addCleanup(self.guest_manager.close)
        self.host = create_app(TorrentNetwork(), self.host_manager)
        self.guest = create_app(TorrentNetwork(self.host), self.guest_manager)
        self.host_client = self.host.test_client()
        self.guest_client = self.guest.test_client()

    def release_seed(self):
        self.seed = None

    def get_metadata(self, job):
        job.handle.connect_peer(("127.0.0.1", self.seed.listen_port()))
        stop = monotonic() + 8
        while monotonic() < stop:
            result = job.status()
            if result["files"] is not None:
                return result
            sleep(0.05)
        self.fail("Seeder did not provide torrent metadata.")

    def stream_bytes(self, app, job, start, stop):
        with app.test_client() as client:
            with client.get(
                f"/api/torrents/{job.id}/stream",
                headers={"Range": f"bytes={start}-{stop - 1}"},
                buffered=True,
            ) as response:
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response.headers["Content-Range"], f"bytes {start}-{stop - 1}/{len(self.data)}")
                self.assertEqual(response.data, self.data[start:stop])

    def verify_room(self, kind):
        if kind == "magnet":
            prepared = self.host_client.post("/api/torrents", json={"magnet": self.magnet})
        else:
            prepared = self.host_client.post("/api/torrents", data={
                "torrent": (io.BytesIO(self.metainfo), "films.torrent"),
            })
        self.assertEqual(prepared.status_code, 201, prepared.get_json())
        host_job = self.host_manager.get(prepared.get_json()["id"])
        files = self.get_metadata(host_job)["files"]
        selected = next(file for file in files if "/selected/" in file["path"].replace("\\", "/"))
        response = self.host_client.post(f"/api/torrents/{host_job.id}/file", json={"index": selected["index"]})
        self.assertEqual(response.status_code, 200, response.get_json())
        start, stop = 0, 72000
        self.stream_bytes(self.host, host_job, start, stop)
        self.assertLess(host_job.handle.file_progress()[selected["index"]], len(self.data))

        result = self.host_client.post("/api/rooms/current", json={"torrent_session": host_job.id, "duration": 120})
        self.assertEqual(result.status_code, 201, result.get_json())
        room = result.get_json()["room"]
        invite = room["invite"]
        room_id = room["id"]
        guest = "0" * 64
        credentials = {"invite": invite, "guest": guest, "room_id": room_id}
        peer_credentials = {**credentials, "invite": invite.rpartition(".")[2]}
        peer_path = "/api/rooms/peer/torrent"
        bridge = {"X-Watch-Party-Bridge": TorrentNetwork.bridge_token}
        self.assertEqual(self.host_client.post(peer_path, json=peer_credentials, headers=bridge).status_code, 403)
        joined = self.guest_client.post("/api/rooms/join", json=credentials)
        self.assertEqual(joined.status_code, 200, joined.get_json())
        self.assertEqual(self.host_client.post(peer_path, json=peer_credentials).status_code, 403)
        guest_room = joined.get_json()["room"]
        guest_job = self.guest_manager.get(guest_room["torrent_session"])
        self.assertNotEqual(guest_job.id, host_job.id)
        self.assertEqual(guest_room["source"], room["source"])
        original = self.host_client.post(peer_path, json=peer_credentials, headers=bridge)
        self.assertEqual(original.get_json(), host_job.payload())
        self.assertEqual(self.guest_client.post("/api/rooms/join", json=credentials).get_json()["room"], guest_room)
        self.get_metadata(guest_job)
        self.assertEqual(guest_job.selected.index, host_job.selected.index)
        with ThreadPoolExecutor(max_workers=2) as workers:
            read = workers.submit(self.stream_bytes, self.guest, guest_job, start, stop)
            seek = workers.submit(self.stream_bytes, self.guest, guest_job, 7_000_000, 7_035_000)
            read.result()
            seek.result()
        self.assertLess(guest_job.handle.file_progress()[selected["index"]], len(self.data))
        self.assertEqual(self.guest_client.get(
            f"/api/torrents/{guest_job.id}/stream", headers={"Range": f"bytes={len(self.data)}-"},
        ).status_code, 416)

        host_playback = f"/api/rooms/current/{room_id}/playback"
        playing = self.host_client.post(host_playback, json={"command": {"action": "play"}})
        self.assertTrue(playing.get_json()["playback"]["playing"])
        self.guest_client.post("/api/rooms/playback", json={**credentials, "command": {"action": "pause"}})
        self.assertFalse(self.host_client.get(host_playback).get_json()["playback"]["playing"])
        self.guest_client.post("/api/rooms/playback", json={**credentials, "command": {"action": "seek", "position": 70}})
        self.assertEqual(self.host_client.get(host_playback).get_json()["playback"]["position"], 70)

        self.host_client.delete("/api/rooms/current", json={"id": room_id})
        self.assertEqual(self.guest_client.post("/api/rooms/playback", json=credentials).status_code, 404)
        self.assertEqual(self.guest_client.get(f"/api/torrents/{guest_job.id}").status_code, 404)

    def test_multifile_torrent_upload(self):
        self.verify_room("torrent")

    def test_magnet(self):
        self.verify_room("magnet")

    def test_single_file_magnet_starts_streaming_without_reconnecting_to_seed(self):
        Path(self.disk.name, "single.mp4").write_bytes(self.data)
        storage = lt.file_storage()
        storage.add_file("single.mp4", len(self.data))
        builder = lt.create_torrent(storage, 64 * 1024, lt.create_torrent.v1_only)
        lt.set_piece_hashes(builder, self.disk.name)
        params = lt.load_torrent_buffer(lt.bencode(builder.generate()))
        params.save_path = self.disk.name
        params.flags |= lt.torrent_flags.seed_mode
        params.flags &= ~(lt.torrent_flags.auto_managed | lt.torrent_flags.paused)
        self.seed.add_torrent(params)
        job = self.host_manager.prepare("magnet", lt.make_magnet_uri(params.ti))
        self.assertTrue(self.get_metadata(job)["stream_url"])
        self.stream_bytes(self.host, job, 0, 72000)

    def test_invalid_source_and_missing_peers(self):
        bad = self.host_client.post("/api/torrents", data={"torrent": (io.BytesIO(b"bad"), "broken.torrent")})
        self.assertEqual(bad.status_code, 400)
        result = self.host_client.post("/api/torrents", json={"magnet": self.magnet})
        status = result.get_json()
        self.assertEqual(status["state"], "waiting_for_peers")
        self.assertIsNone(status["stream_url"])
        self.assertEqual(self.host_client.delete(f"/api/torrents/{status['id']}", json={}).status_code, 204)

    def test_torrent_without_mp4_reports_unsupported(self):
        Path(self.disk.name, "film.mkv").write_bytes(b"sample")
        storage = lt.file_storage()
        storage.add_file("film.mkv", 6)
        builder = lt.create_torrent(storage, 64 * 1024, lt.create_torrent.v1_only)
        lt.set_piece_hashes(builder, self.disk.name)
        metadata = lt.bencode(builder.generate())
        job = self.host_manager.prepare("torrent", metadata)
        status = job.status()
        self.assertEqual(status["state"], "unsupported")
        self.assertIsNone(status["stream_url"])


if __name__ == "__main__":
    unittest.main()
