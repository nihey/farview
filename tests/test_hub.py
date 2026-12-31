"""Tests for the authenticated TLS hub server."""

import json
import ssl
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from farview.hub import create_server, hub_fingerprint, is_allowed_client  # noqa: E402
from farview.imaging import encode_png  # noqa: E402


class HubServerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.hub_dir = Path(self.tmp.name) / "hub"
        self.server, self.fp = create_server(host="127.0.0.1", port=0, folder=self.hub_dir)
        self.port = self.server.server_address[1]
        self.token = self.server.token
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)

        self.ssl_ctx = ssl.create_default_context()
        self.ssl_ctx.check_hostname = False
        self.ssl_ctx.verify_mode = ssl.CERT_NONE

    def _stop(self) -> None:
        self.server.shutdown()
        self.server.pool.close()
        self.server.server_close()

    def _request(
        self, path: str, token: str | None = None, body: dict | None = None
    ) -> tuple[int, dict, bytes]:
        headers = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            f"https://127.0.0.1:{self.port}{path}", data=data, headers=headers
        )
        try:
            with urllib.request.urlopen(req, context=self.ssl_ctx, timeout=5) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    def test_requires_valid_bearer_token(self) -> None:
        code, _, _ = self._request("/api/targets", token=None)
        self.assertEqual(code, 401)
        code, _, _ = self._request("/api/targets", token="wrong-token")
        self.assertEqual(code, 401)

    def test_lists_targets_and_serves_android_screen_and_control(self) -> None:
        fake_machines = [
            {
                "id": "phone",
                "name": "Phone",
                "protocol": "android",
            },
            {
                "id": "mac",
                "name": "Mac",
                "protocol": "vnc",
                "host": "192.0.2.9",
                "username": "alice",
                "password": "secret",
            },
        ]
        sample_png = encode_png(bytes([255, 0, 0] * 16), 4, 4)
        adb_calls: list[list[str]] = []

        with (
            mock.patch("farview.hub.load_machines", return_value=fake_machines),
            mock.patch("farview.hub.find_machine", return_value=fake_machines[0]),
            mock.patch("farview.hub.StatsStream", side_effect=lambda *a, **kw: mock.MagicMock()),
            mock.patch("farview.hub.identify_phone", return_value="EMU1"),
            mock.patch("farview.hub.android_screenshot", return_value=sample_png),
            mock.patch(
                "farview.hub._run_adb",
                side_effect=lambda m, args, serial=None: adb_calls.append(args),
            ),
        ):
            code, _, raw = self._request("/api/targets", token=self.token)
            self.assertEqual(code, 200)
            data = json.loads(raw)
            self.assertEqual([t["id"] for t in data["targets"]], ["phone", "mac"])
            # Credentials and hosts must never appear in /api/targets.
            self.assertNotIn("secret", raw.decode())
            self.assertNotIn("192.0.2.9", raw.decode())
            self.assertNotIn("alice", raw.decode())

            code, hdrs, img = self._request(
                "/api/screen/phone?max_w=320&max_h=320", token=self.token
            )
            self.assertEqual(code, 200)
            self.assertIn(hdrs.get("Content-Type"), ("image/jpeg", "image/png"))
            self.assertEqual(hdrs.get("X-Farview-Width"), "4")
            self.assertEqual(hdrs.get("X-Farview-Height"), "4")
            self.assertEqual(hdrs.get("X-Farview-Control"), "1")
            self.assertGreater(len(img), 20)

            code, _, _ = self._request(
                "/api/control/phone", token=self.token, body={"action": "tap", "x": 10, "y": 20}
            )
            self.assertEqual(code, 200)
            self.assertEqual(adb_calls, [["shell", "input", "tap", "10", "20"]])

    def test_private_network_filter_and_fingerprint_format(self) -> None:
        self.assertTrue(is_allowed_client("100.64.0.10"))
        self.assertTrue(is_allowed_client("10.0.0.5"))
        self.assertTrue(is_allowed_client("127.0.0.1"))
        self.assertFalse(is_allowed_client("8.8.8.8"))
        self.assertEqual(len(hub_fingerprint(self.hub_dir / "hub.crt").split(":")), 32)


if __name__ == "__main__":
    unittest.main()
