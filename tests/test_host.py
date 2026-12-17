"""Run with: python -m unittest discover -s tests -v   (needs pyserial)"""
import datetime as dt
import io
import json
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "host"))
import claude_usage  # noqa: E402
import kota_usb  # noqa: E402

USAGE = {"five_hour": {"utilization": 10}, "seven_day": {"utilization": 3}}


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


class RenewTests(unittest.TestCase):
    def setUp(self):
        self.creds = Path(tempfile.mkdtemp()) / ".credentials.json"
        claude_usage.CREDENTIALS = self.creds
        self.calls = []
        self._orig = claude_usage.urllib.request.urlopen

    def tearDown(self):
        claude_usage.urllib.request.urlopen = self._orig

    def script(self, *responses):
        queue = list(responses)

        def urlopen(req, timeout=0):
            self.calls.append((req.full_url, req.headers.get("Authorization")))
            r = queue.pop(0)
            if isinstance(r, int):
                raise urllib.error.HTTPError(req.full_url, r, "x", {}, None)
            return _Resp(json.dumps(r).encode())
        claude_usage.urllib.request.urlopen = urlopen

    def write(self, expires_in):
        self.creds.write_text(json.dumps({
            "claudeAiOauth": {"accessToken": "old", "refreshToken": "r1",
                              "expiresAt": int((time.time() + expires_in) * 1000)},
            "mcpOAuth": {"keep": 1}}))

    def test_valid_token_is_used_as_is(self):
        self.write(3600)
        self.script(USAGE)
        self.assertEqual(claude_usage.fetch_usage(), USAGE)
        self.assertEqual(self.calls, [(claude_usage.USAGE_URL, "Bearer old")])

    def test_expiring_token_renews_falls_back_and_saves(self):
        self.write(60)
        self.script(403, {"access_token": "new", "refresh_token": "r2", "expires_in": 28800}, USAGE)
        self.assertEqual(claude_usage.fetch_usage(), USAGE)
        self.assertEqual([c[0] for c in self.calls[:2]], list(claude_usage.TOKEN_URLS))
        self.assertEqual(self.calls[2][1], "Bearer new")
        saved = json.loads(self.creds.read_text())
        self.assertEqual(saved["claudeAiOauth"]["refreshToken"], "r2")
        self.assertEqual(saved["mcpOAuth"], {"keep": 1})

    def test_401_renews_and_retries(self):
        self.write(3600)
        self.script(401, {"access_token": "new2", "expires_in": 100}, USAGE)
        self.assertEqual(claude_usage.fetch_usage(), USAGE)
        self.assertEqual(self.calls[2][1], "Bearer new2")

    def test_rejected_refresh_leaves_file_alone(self):
        self.write(60)
        before = self.creds.read_text()
        self.script(400)
        with self.assertRaisesRegex(RuntimeError, "/login"):
            claude_usage.fetch_usage()
        self.assertEqual(self.creds.read_text(), before)

    def test_missing_login(self):
        self.creds.write_text("{}")
        with self.assertRaisesRegex(RuntimeError, "/login"):
            claude_usage.fetch_usage()


class FrameTests(unittest.TestCase):
    def test_frame(self):
        now = 1_000_000.0
        iso = dt.datetime.fromtimestamp(now + 3600, dt.timezone.utc).isoformat()
        usage = {"five_hour": {"utilization": 33.6, "resets_at": iso}, "seven_day": None}
        self.assertEqual(kota_usb.build_frame(usage, now), b"Q1 34 3600 300 -1 0 0")


if __name__ == "__main__":
    unittest.main()
