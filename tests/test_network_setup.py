import io
from types import SimpleNamespace
import unittest

from watch_party.app import create_app
from watch_party.network import NetworkSetup, _parse_status
from watch_party.rooms.state import VideoSource


class NetworkSwitchTests(unittest.TestCase):
    def setUp(self):
        self.setup = NetworkSetup()
        self.pipe = io.StringIO()
        self.setup._process = SimpleNamespace(stdin=self.pipe)
        self.setup._status = _parse_status(
            '{"state":"connected","room_ip":"100.64.0.1","room_proxy_port":5001,"can_switch_network":true}'
        )
        self.app = create_app(self.setup)
        self.rooms = self.app.extensions["watch_party_rooms"]
        self.addCleanup(self.rooms.close)
        self.addCleanup(self.app.extensions["watch_party_torrents"].close)
        self.client = self.app.test_client()

    def switch(self, origin="http://localhost"):
        return self.client.post("/api/network/switch", json={}, headers={"Origin": origin})

    def test_switch_requires_app_origin_and_accepts_only_one_request(self):
        self.assertEqual(self.switch("https://other.example").status_code, 403)
        self.assertEqual(self.pipe.getvalue(), "")

        response = self.switch()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["state"], "connecting")
        self.assertIsNone(self.setup.room_address())
        self.assertEqual(self.switch().status_code, 409)
        self.assertEqual(self.pipe.getvalue(), "switch-network\n")

    def test_switch_preserves_active_hosted_room(self):
        self.rooms.create(VideoSource("video", "Example.mp4"), "100.64.0.1")

        response = self.switch()
        self.assertEqual(response.status_code, 409)
        self.assertIn("hosted room", response.get_json()["error"])
        self.assertEqual(self.pipe.getvalue(), "")
        self.assertIsNotNone(self.rooms.active("100.64.0.1"))

    def test_older_helper_cannot_receive_switch_command(self):
        self.setup._status = _parse_status(
            '{"state":"connected","room_ip":"100.64.0.1","room_proxy_port":5001}'
        )
        self.assertNotIn("can_switch_network", self.setup.status())
        self.assertEqual(self.switch().status_code, 409)
        self.assertEqual(self.pipe.getvalue(), "")
