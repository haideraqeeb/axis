import io
import json
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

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
        profile = Path(self.enterContext(TemporaryDirectory()))
        self.host_profile = profile / "host"
        self.host = create_app(MediaNetwork(), settings_dir=self.host_profile)
        self.guest = create_app(MediaNetwork(self.host), settings_dir=profile / "guest")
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

    def test_subdl_search_and_import_share_a_track_with_the_guest(self):
        self.create_room()
        self.assertEqual(self.join().status_code, 200)
        self.assertEqual(self.host_client.put("/api/settings/subdl", json={"api_key": "fixture-key"}).status_code, 200)
        archive = io.BytesIO()
        with ZipFile(archive, "w") as subtitles:
            subtitles.writestr("Film.English.srt", SRT)
        provider_response = {
            "status": True,
            "results": [{"name": "Film", "year": 2023}],
            "subtitles": [{
                "url": "/subtitle/123-456.zip", "release_name": "Film.2023.BluRay", "language": "English",
            }],
        }
        url = self.host_url + "/subtitles/subdl"
        with patch("watch_party.subtitles.subdl._get", side_effect=[
            json.dumps(provider_response).encode(), archive.getvalue(), archive.getvalue(),
        ]) as get:
            search = self.host_client.post(url + "/search", json={
                "query": "Film 🎬.mp4", "language": "EN",
            })
            self.assertEqual(search.status_code, 200)
            self.assertNotIn(b"fixture-key", search.get_data())
            self.assertEqual(search.get_json()["movie"], "Film (2023)")
            host, path, _ = get.call_args.args
            self.assertEqual(host, "api.subdl.com")
            params = parse_qs(urlsplit(path).query)
            self.assertEqual(params["file_name"], ["Film 🎬.mp4"])
            self.assertEqual(params["api_key"], ["fixture-key"])
            item = search.get_json()["subtitles"][0]
            added = self.host_client.post(url + "/import", json={"path": item["path"], "name": item["name"]})
            self.assertEqual(added.status_code, 201)
            retried = self.host_client.post(url + "/import", json={"path": item["path"], "name": item["name"]})
            self.assertEqual(retried.status_code, 201)
            self.assertEqual(retried.get_json(), added.get_json())
            self.assertEqual(get.call_args.args[:2], ("dl.subdl.com", "/subtitle/123-456.zip"))

        track_id = added.get_json()["subtitles"]["selected"]
        playback = self.guest_client.post("/api/rooms/playback", json=self.seat).get_json()["playback"]
        self.assertEqual(playback["subtitles"]["selected"], track_id)
        self.assertEqual(playback["revision"], 0)
        track = self.guest_client.get(self.guest_url + "/subtitles/" + track_id)
        self.assertEqual(track.mimetype, "text/vtt")
        self.assertIn(b"00:00:01.010 --> 00:00:03.020", track.get_data())

    def test_subdl_rejects_invalid_downloads_without_altering_room_subtitles(self):
        self.create_room()
        url = self.host_url + "/subtitles/subdl/import"
        with patch("watch_party.subtitles.subdl._get", return_value=b"Invalid SRT") as get:
            outside_provider = self.host_client.post(url, json={"path": "https://example.com/subtitle/123.zip"})
            self.assertEqual(outside_provider.status_code, 400)
            get.assert_not_called()
            invalid = self.host_client.post(url, json={"path": "/subtitle/123/file456", "name": "Film.srt"})
            self.assertEqual(invalid.status_code, 502)
        playback = self.host_client.get(self.host_url + "/playback").get_json()["playback"]
        self.assertEqual(playback["subtitles"]["tracks"], [])

    def test_subdl_settings_persist_locally_and_control_room_search(self):
        self.create_room()
        settings_url = "/api/settings/subdl"
        search_url = self.host_url + "/subtitles/subdl/search"
        query = {"query": "Film", "language": "EN"}
        self.assertEqual(self.host_client.get(settings_url).get_json(), {"configured": False})
        with patch("watch_party.subtitles.subdl._get") as provider:
            self.assertEqual(self.host_client.post(search_url, json=query).status_code, 409)
            provider.assert_not_called()
        self.assertEqual(self.host_client.put(settings_url, json={"api_key": ""}).status_code, 400)
        cross_origin = self.host_client.put(settings_url, json={"api_key": "fixture-key"},
                                           headers={"Origin": "https://example.com"})
        self.assertEqual(cross_origin.status_code, 403)
        saved = self.host_client.put(settings_url, json={"api_key": " fixture-key "})
        self.assertEqual(saved.get_json(), {"configured": True})
        self.assertEqual(saved.headers["Cache-Control"], "no-store")
        self.assertEqual(self.guest_client.get(settings_url).get_json(), {"configured": False})

        restarted = create_app(MediaNetwork(), settings_dir=self.host_profile).test_client()
        self.assertEqual(restarted.get(settings_url).get_json(), {"configured": True})
        self.assertEqual(restarted.put(settings_url, json={"api_key": "replacement"}).get_json(), {"configured": True})
        with patch("watch_party.subtitles.subdl._get", return_value=b'{"status": true, "subtitles": []}') as provider:
            self.assertEqual(self.host_client.post(search_url, json=query).status_code, 200)
            params = parse_qs(urlsplit(provider.call_args.args[1]).query)
            self.assertEqual(params["api_key"], ["replacement"])
        self.assertEqual(restarted.delete(settings_url, json={}).get_json(), {"configured": False})
        self.assertEqual(self.host_client.get(settings_url).get_json(), {"configured": False})


if __name__ == "__main__":
    unittest.main()
