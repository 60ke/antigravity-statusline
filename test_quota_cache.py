"""Manual quota snapshot import, isolation and fallback."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import status


class ManualQuotaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / "quota.json"
        self.state = self.root / "state.json"
        self.env = {**os.environ, "AGY_STATUS_STATE": str(self.state), "AGY_QUOTA_CACHE": str(self.cache)}
        paths = mock.patch.object(status, "QUOTA_CACHE_FILE", self.cache)
        paths.start()
        self.addCleanup(paths.stop)
        limits = mock.patch.dict(os.environ, {"AGY_QUOTA_MAX_AGE_SECONDS": "900"})
        limits.start()
        self.addCleanup(limits.stop)

    def import_usage(self, text, *args, check=True):
        return subprocess.run([sys.executable, Path(__file__).with_name("agy-quota-cache.py"), *args],
                              input=text.encode(), env=self.env, capture_output=True, check=check, timeout=3)

    def test_import_replaces_snapshot_and_respects_overrides(self):
        self.state.write_text(json.dumps({"email": "first@example.com", "plan_tier": "Pro"}))
        self.import_usage("Gemini Pro\n80% refreshes in 2h\nClaude Opus\nQuota available")
        old = status.read_json_file(self.cache)
        self.assertEqual(set(old["models"]), {"geminipro", "claudeopus"})
        self.assertEqual(old["scope"]["email"], "first@example.com")
        usage_file = self.root / "usage.txt"
        usage_file.write_text("Gemini Pro\n20%", encoding="utf-8-sig")
        self.import_usage("", str(usage_file))
        self.assertEqual(set(status.read_json_file(self.cache)["models"]), {"geminipro"})
        self.import_usage("Claude Opus\n41%", "--email", "next@example.com", "--plan", "Ultra")
        snapshot = status.read_json_file(self.cache)
        self.assertEqual(snapshot["scope"], {"email": "next@example.com", "plan_tier": "Ultra"})
        self.assertEqual(set(snapshot["models"]), {"claudeopus"})
        self.assertEqual(snapshot["models"]["claudeopus"]["remaining_percentage"], 41)
        if os.name != "nt":
            self.assertEqual(self.cache.stat().st_mode & 0o777, 0o600)
        original = self.cache.read_bytes()
        self.assertNotEqual(self.import_usage("no rows", check=False).returncode, 0)
        self.assertEqual(self.cache.read_bytes(), original)

    def test_missing_scope_requires_email_and_switch_drops_previous_plan(self):
        self.assertNotEqual(self.import_usage("Gemini\n41%", check=False).returncode, 0)
        self.assertFalse(self.cache.exists())
        self.state.write_text('{"email":"previous","plan_tier":"Ultra"}')
        self.import_usage("Gemini\n41%", "--email", "next")
        self.assertEqual(status.read_json_file(self.cache)["scope"], {"email": "next", "plan_tier": ""})

    def test_payload_priority_and_scope(self):
        self.import_usage("Gemini Pro\n41%", "--email", "ME@example.com", "--plan", "Pro")
        payload = {"model": "Gemini Pro", "email": "me@example.com", "plan_tier": "Google AI Pro"}
        self.assertIn("Quota: 41%", status.render(payload))
        payload["quota"] = {"gemini-5h": {"remaining_fraction": 0.68}}
        with mock.patch.object(status, "read_json_file", side_effect=AssertionError):
            self.assertIn("5h: 68%", status.render(payload))
        payload["quota"] = {"gemini-fortnight": {"remaining_fraction": 0.68}}
        self.assertIn("Quota: 41%", status.render(payload))
        for change in ({"email": "someone-else"}, {"email": ""}, {"plan_tier": "Ultra"},
                       {"model": "Gemini"}, {"model": None}):
            self.assertNotIn("⬡", status.render({**payload, **change}))

    def test_only_current_snapshot_version_is_trusted(self):
        self.import_usage("Gemini\n45%", "--email", "user")
        snapshot = status.read_json_file(self.cache)
        self.assertEqual(snapshot.pop("snapshot_version"), 2)
        payload = {"model": "Gemini", "email": "user"}
        for marker in ({}, {"snapshot_version": 1}, {"snapshot_version": 3}, {"snapshot_version": "2"}):
            self.cache.write_text(json.dumps({**snapshot, **marker}))
            self.assertNotIn("Quota: 45%", status.render(payload))
        self.import_usage("Gemini\n28%", "--email", "user")
        self.assertIn("Quota: 28%", status.render(payload))

    def test_expired_invalid_or_untrusted_cache(self):
        self.import_usage("Gemini\n45%", "--email", "user")
        original = status.read_json_file(self.cache)
        payload = {"model": "Gemini", "email": "user"}
        for changes in ({"timestamp": 0}, {"timestamp": time.time() + 100}, {"timestamp": "bad"},
                        {"timestamp": time.time() - 901}, {"scope": []}, {"models": []},
                        {"models": {"gemini": {"source": "/usage", "remaining_percentage": "NaN"}}},
                        {"models": {"gemini": {"source": "local_language_server", "remaining_percentage": 99}}}):
            self.cache.write_text(json.dumps({**original, **changes}))
            self.assertNotIn("⬡", status.render(payload))
        for contents in ("{", "null", "[]"):
            self.cache.write_text(contents)
            self.assertNotIn("⬡", status.render(payload))
