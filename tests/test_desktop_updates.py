import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import desktop_updates as updates
from desktop_updates import fetch_release


class DesktopUpdatesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.service = updates.Updates(self.home)
        self.enterContext(patch.object(updates, "VERSION", "0.6.2"))
        self.fetch = self.enterContext(patch.object(updates, "fetch_release"))
        self.fetch.return_value = {"version": "0.6.10", "notes": ["new"]}

    def call(self, action="auto", **kwargs):
        return self.service.handle(dict(action=action, **kwargs))

    def test_once_daily_and_later(self):
        self.assertEqual(self.call()["latest"], "0.6.10")
        self.call("later", version="0.6.10")
        self.service = updates.Updates(self.home)
        self.assertIsNone(self.call()["latest"])
        self.fetch.assert_called_once()
        with patch.object(updates, "date") as clock:
            clock.today.return_value.isoformat.return_value = "2030-01-02"
            self.assertEqual(self.call()["latest"], "0.6.10")
            self.assertEqual(self.fetch.call_count, 2)

    def test_skip_only_one_version(self):
        self.call()
        self.call("skip", version="0.6.10")
        self.assertIsNone(self.call()["latest"])
        self.assertEqual(self.call("check")["latest"], "0.6.10")
        self.fetch.return_value = {"version": "0.7.0", "notes": []}
        self.call("check")
        self.assertEqual(self.call()["latest"], "0.7.0")

    def test_opt_out_and_manual_retry(self):
        self.call("settings", enabled=False)
        self.service = updates.Updates(self.home)
        self.assertFalse(self.call()["enabled"])
        self.fetch.assert_not_called()
        self.fetch.side_effect = TimeoutError()
        self.assertTrue(self.call("check")["error"])
        self.fetch.side_effect = None
        self.assertEqual(self.call("check")["latest"], "0.6.10")

    def test_no_downgrade_or_equal_release(self):
        for version in ("0.6.1", "0.6.2"):
            self.fetch.return_value = {"version": version, "notes": []}
            self.assertIsNone(self.call("check")["latest"])

    def test_manifest_validation(self):
        for raw in (b'{}', b'{"version":"1.0.beta"}', b'[]', b'not json'):
            with patch("urllib.request.urlopen", return_value=io.BytesIO(raw)):
                with self.assertRaises(ValueError):
                    fetch_release()
