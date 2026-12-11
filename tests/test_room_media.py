import io
import unittest
from hashlib import sha256
from unittest.mock import patch

from test_playback import LoopbackNetwork
from watch_party.app import create_app
from watch_party.media.shared import CHUNK_SIZE, SharedVideo

SRT = b"\xef\xbb\xbf1\r\n00:00:01,010 --> 00:00:03,020\r\nHello\r\n"
VTT = b"WEBVTT\n\n00:04.001 --> 00:05.002 line:80%\nSecond track\n"


class MediaResponse(io.BytesIO):
    def __init__(self, response):
        super().__init__(response.get_data())
        self.status = response.status_code
        self.getheader = response.headers.get


class MediaNetwork(LoopbackNetwork):
    def open_room_media(self, address, payload, *, method, byte_range):
        path = "subtitle" if "track_id" in payload else "video"
        headers = {"X-Watch-Party-Bridge": self.bridge_token}
        if byte_range is not None:
            headers["Range"] = byte_range
        with self.host.test_client() as client:
            response = client.open(
                f"/api/rooms/peer/{path}", method="HEAD" if method == "HEAD" else "POST",
                json=payload, headers=headers,
            )
            upstream = MediaResponse(response)
            return upstream, upstream


class RoomMediaTests(unittest.TestCase):
    def setUp(self):
        self.host = create_app(MediaNetwork())
        self.guest = create_app(MediaNetwork(self.host))
        self.store = self.host.extensions["watch_party_rooms"]
        self.addCleanup(self.store.close)
        self.host_client = self.host.test_client()
        self.guest_client = self.guest.test_client()

    def upload(self, content=b"film bytes", **request_options):
        return self.host_client.post(
            "/api/rooms/current/video", data=content, content_type="video/mp4",
            headers={"X-Watch-Party-Filename": "Film%20%F0%9F%8E%AC.mp4", "X-Watch-Party-Duration": "12.25"},
            **request_options,
        )

    def create_room(self, content=b"film bytes"):
        created = self.upload(content)
        self.assertEqual(created.status_code, 201)
        room = created.get_json()["room"]
        self.assertTrue(room["source"]["shared_video"])
        self.assertEqual(room["source"]["title"], "Film 🎬.mp4")
        self.assertEqual(room["source"]["local_video"]["sha256"], sha256(content).hexdigest())
        room_id = room["id"]
        self.seat = {"room_id": room_id, "invite": room["invite"], "guest": "0" * 64}
        self.host_url = f"/api/rooms/current/{room_id}"
        self.guest_url = f"/api/rooms/guest/{room_id}"

    def join(self):
        return self.guest_client.post("/api/rooms/join", json=self.seat)

    def add_subtitle(self, name, data):
        return self.host_client.post(self.host_url + "/subtitles", data={"subtitle": (io.BytesIO(data), name)})

    def test_host_and_joined_guest_can_seek_with_same_ranges(self):
        data = bytes(range(256)) * (CHUNK_SIZE // 256 + 4)
        self.create_room(data)
        self.assertEqual(self.guest_client.get(self.guest_url + "/video").status_code, 403)
        joined = self.join()
        self.assertEqual(joined.status_code, 200)
        self.assertIn("HttpOnly", joined.headers["Set-Cookie"])
        self.assertIn("SameSite=Strict", joined.headers["Set-Cookie"])
        for client, url in ((self.host_client, self.host_url), (self.guest_client, self.guest_url)):
            url += "/video"
            response = client.get(url)
            self.assertEqual(response.get_data(), data)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Accept-Ranges"], "bytes")
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            response = client.head(url, headers={"Range": "bytes=8-12"})
            self.assertEqual(response.status_code, 206)
            self.assertEqual(response.headers["Content-Length"], "5")
            self.assertEqual(response.headers["Content-Range"], f"bytes 8-12/{len(data)}")
            self.assertEqual(response.get_data(), b"")
            for header, expected in (
                ("bytes=1-5", data[1:6]), ("bytes=-4", data[-4:]), ("bytes=80-", data[80:]),
            ):
                response = client.get(url, headers={"Range": header})
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response.get_data(), expected)
            response = client.get(url, headers={"Range": f"bytes={len(data)}-"})
            self.assertEqual(response.status_code, 416)
            self.assertEqual(response.headers["Content-Range"], f"bytes */{len(data)}")

    def test_guest_seat_is_required_for_all_private_media(self):
        self.create_room()
        video = self.store.shared_video(self.seat["room_id"])
        track_id = self.add_subtitle("English.srt", SRT).get_json()["subtitles"]["selected"]
        subtitle_path = f"/subtitles/{track_id}"
        self.assertEqual(self.host_client.post("/api/rooms/peer/video", json=self.seat).status_code, 403)
        self.assertEqual(self.guest_client.get(self.guest_url + subtitle_path).status_code, 403)
        self.assertEqual(self.join().status_code, 200)
        intruder = self.guest.test_client()
        self.assertEqual(intruder.post("/api/rooms/join", json={**self.seat, "guest": "a" * 64}).status_code, 409)
        self.assertEqual(intruder.get(self.guest_url + "/video").status_code, 403)
        self.assertEqual(intruder.get(self.guest_url + subtitle_path).status_code, 403)
        self.assertEqual(self.guest_client.get(self.guest_url + subtitle_path).status_code, 200)
        self.host_client.delete("/api/rooms/current", json={"id": self.seat["room_id"]})
        self.assertEqual(list(video.chunks(0, video.size)), [])
        self.assertEqual(self.guest_client.get(self.guest_url + "/video").status_code, 404)
        self.assertEqual(self.guest_client.get(self.guest_url + subtitle_path).status_code, 404)

    def test_upload_failure_leaves_no_room(self):
        with patch("watch_party.media.shared.TemporaryFile", side_effect=OSError("disk full")):
            self.assertEqual(self.upload().status_code, 507)
        temporary = io.BytesIO()
        with patch("watch_party.media.shared.TemporaryFile", return_value=temporary):
            result = self.upload(b"short", environ_overrides={"CONTENT_LENGTH": "100"})
        self.assertEqual(result.status_code, 400)
        self.assertTrue(temporary.closed)
        self.assertIsNone(self.store.active("100.64.0.1"))
        self.assertEqual(self.upload().status_code, 201)
        self.assertEqual(self.upload().status_code, 409)

    def test_subtitle_tracks_follow_selection_and_leave_timeline_revision_alone(self):
        self.create_room()
        first = self.add_subtitle("English.srt", SRT)
        self.assertEqual(first.status_code, 201)
        first_id = first.get_json()["subtitles"]["selected"]
        second = self.add_subtitle("Other.vtt", VTT)
        self.assertEqual(second.status_code, 201)
        second_id = second.get_json()["subtitles"]["selected"]
        self.assertEqual(self.join().status_code, 200)
        uri = self.guest_url + "/subtitles/"
        self.assertEqual(self.guest_client.get(uri + second_id).get_data(), VTT)
        converted = self.guest_client.get(uri + first_id)
        self.assertEqual(converted.mimetype, "text/vtt")
        self.assertIn(b"00:00:01.010 --> 00:00:03.020", converted.get_data())
        self.host_client.post(self.host_url + "/playback", json={"command": {"action": "seek", "position": 4.5}})
        for selected in (first_id, None):
            response = self.guest_client.post("/api/rooms/playback", json={
                **self.seat, "command": {"action": "subtitle", "track_id": selected},
            })
            self.assertEqual(response.status_code, 200)
            snapshot = response.get_json()["playback"]
            self.assertEqual(snapshot["revision"], 1)
            self.assertEqual(snapshot["position"], 4.5)
            self.assertEqual(snapshot["subtitles"]["selected"], selected)
            self.assertEqual(self.host_client.get(self.host_url + "/playback").get_json()["playback"]["subtitles"], snapshot["subtitles"])
        self.assertEqual(self.join().status_code, 200)
        rejoined = self.guest_client.post("/api/rooms/playback", json=self.seat).get_json()["playback"]
        self.assertIsNone(rejoined["subtitles"]["selected"])
        self.assertEqual(rejoined["position"], 4.5)

    def test_invalid_subtitle_uploads_keep_current_tracks(self):
        self.create_room()
        for name, data in (("not-a-caption.txt", SRT), ("empty.srt", b""), ("bad.vtt", b"WEBVTT\n\nblah")):
            with self.subTest(name=name):
                self.assertEqual(self.add_subtitle(name, data).status_code, 400)
        with patch("watch_party.rooms.media.MAX_SUBTITLE_SIZE", 128):
            self.assertEqual(self.add_subtitle("large.srt", b"x" * 129).status_code, 413)
        playback = self.host_client.get(self.host_url + "/playback").get_json()["playback"]
        self.assertEqual(playback["subtitles"]["tracks"], [])


if __name__ == "__main__":
    unittest.main()
