import unittest
from concurrent.futures import ThreadPoolExecutor

from watch_party.app import create_app
from watch_party.rooms.state import RoomStore


class LoopbackNetwork:
    bridge_token = "test-bridge"

    def __init__(self, host=None):
        self.host = host

    def room_address(self):
        return "100.64.0.1"

    def _forward(self, path, payload):
        with self.host.test_client() as client:
            response = client.post(
                f"/api/rooms/peer/{path}", json=payload,
                headers={"X-Watch-Party-Bridge": self.bridge_token},
            )
        return response.status_code, response.get_json()

    def join_room(self, address, payload):
        return self._forward("join", payload)

    def room_playback(self, address, payload):
        return self._forward("playback", payload)


class PlaybackTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.host = create_app(LoopbackNetwork())
        self.host.extensions["watch_party_rooms"] = RoomStore(lambda: self.now)
        self.guest = create_app(LoopbackNetwork(self.host))
        self.host_client = self.host.test_client()
        self.guest_client = self.guest.test_client()
        self.source = {
            "kind": "video", "name": "film.mp4",
            "local_video": {"sha256": "a" * 64, "duration": 120},
        }
        response = self.host_client.post("/api/rooms/current", json={"source": self.source})
        self.assertEqual(response.status_code, 201)
        room = response.get_json()["room"]
        self.host_path = f"/api/rooms/current/{room['id']}/playback"
        self.seat = {"room_id": room["id"], "invite": room["invite"], "guest": "0" * 64}

    def join(self):
        return self.guest_client.post("/api/rooms/join", json=self.seat)

    def send(self, action=None, *, guest=False, **fields):
        if guest:
            data = dict(self.seat)
            if action is not None:
                data["command"] = {"action": action, **fields}
            response = self.guest_client.post("/api/rooms/playback", json=data)
        elif action is None:
            response = self.host_client.get(self.host_path)
        else:
            response = self.host_client.post(self.host_path, json={"command": {"action": action, **fields}})
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()["playback"]

    def test_both_viewers_control_one_timeline_and_join_late(self):
        self.assertFalse(self.send()["playing"])
        self.assertEqual(self.send("seek", position=20)["position"], 20)
        self.assertTrue(self.send("play")["playing"])
        self.now += 2
        joined = self.join()
        self.assertEqual(joined.status_code, 200)
        self.assertEqual(joined.get_json()["room"]["source"]["local_video"], self.source["local_video"])
        self.assertEqual(self.send(guest=True)["position"], 22)

        seek = self.send("seek", guest=True, position=50)
        self.assertTrue(seek["playing"])
        self.now += 2
        paused = self.send("pause", guest=True)
        self.assertEqual(paused["position"], 52)
        self.assertFalse(paused["playing"])
        self.assertGreater(paused["revision"], seek["revision"])
        self.now += 5
        self.assertEqual(self.join().status_code, 200)
        refreshed = self.send(guest=True)
        self.assertEqual(refreshed["position"], paused["position"])
        self.assertEqual(refreshed["revision"], paused["revision"])
        self.assertGreater(refreshed["sampled_at"], paused["sampled_at"])

    def test_seek_is_bounded_and_playing_again_at_the_end_restarts(self):
        self.assertEqual(self.send("seek", position=-5)["position"], 0)
        self.assertEqual(self.send("seek", position=130)["position"], 120)
        self.assertEqual(self.send("play")["position"], 0)
        self.now += 121
        ended = self.send()
        self.assertFalse(ended["playing"])
        self.assertEqual(ended["position"], 120)
        self.assertEqual(self.send()["revision"], ended["revision"])
        replayed = self.send("play")
        self.assertTrue(replayed["playing"])
        self.assertEqual(replayed["position"], 0)

    def test_concurrent_commands_have_distinct_revisions(self):
        self.join()

        def seek(position):
            if position == 20:
                with self.host.test_client() as client:
                    response = client.post(
                        self.host_path, json={"command": {"action": "seek", "position": position}},
                    )
            else:
                with self.guest.test_client() as client:
                    response = client.post("/api/rooms/playback", json={
                        **self.seat, "command": {"action": "seek", "position": position},
                    })
            self.assertEqual(response.status_code, 200)
            return response.get_json()["playback"]

        with ThreadPoolExecutor(max_workers=2) as executor:
            samples = list(executor.map(seek, (20, 30)))
        self.assertEqual(sorted(sample["revision"] for sample in samples), [1, 2])
        self.assertEqual(self.send(), max(samples, key=lambda sample: sample["revision"]))

    def test_playback_does_not_claim_a_seat_or_accept_stale_credentials(self):
        path = "/api/rooms/playback"
        self.assertEqual(self.guest_client.post(path, json=self.seat).status_code, 403)
        self.assertEqual(self.join().status_code, 200)
        self.assertEqual(self.guest_client.post(path, json={**self.seat, "guest": "9" * 64}).status_code, 403)
        self.assertEqual(self.guest_client.post(path, json={**self.seat, "room_id": "old"}).status_code, 404)
        self.assertEqual(self.host_client.post("/api/rooms/peer/playback", json=self.seat).status_code, 403)
        self.host_client.delete("/api/rooms/current", json={"id": self.seat["room_id"]})
        self.assertEqual(self.host_client.get(self.host_path).status_code, 404)
        self.assertEqual(self.guest_client.post(path, json=self.seat).status_code, 404)

    def test_invalid_commands_do_not_change_playback(self):
        for value in (None, True, "15", float("nan"), float("inf"), 10**500):
            with self.subTest(value=value):
                response = self.host_client.post(
                    self.host_path, json={"command": {"action": "seek", "position": value}},
                )
                self.assertEqual(response.status_code, 400)
        self.assertEqual(self.send()["revision"], 0)


if __name__ == "__main__":
    unittest.main()
