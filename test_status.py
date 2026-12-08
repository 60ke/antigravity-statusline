#!/usr/bin/env python3
"""Unit tests for Antigravity CLI status line quota tracking and rendering."""
import copy
import io
import json
import os
from pathlib import Path
import queue
import select
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import status


def make_payload(model="Gemini 4 Neon (High)", quota=None, extra=None):
    future_5h = (datetime.now(timezone.utc) + timedelta(hours=3, minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    future_wk = (datetime.now(timezone.utc) + timedelta(days=5, hours=12)).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = {
        "agent_state": "working",
        "context_window": {
            "remaining_percentage": 92.4,
            "total_input_tokens": 34000,
            "total_output_tokens": 1200,
        },
        "conversation_id": "conv-1",
        "cwd": "/tmp",
        "email": "user@example.com",
        "model": {"id": model, "display_name": model} if isinstance(model, str) else model,
        "plan_tier": "Google AI Pro",
        "quota": {
            "3p-5h": {
                "remaining_fraction": 1,
                "reset_in_seconds": 0,
                "reset_time": "1970-01-01T00:00:00Z",
            },
            "3p-weekly": {
                "remaining_fraction": 1,
                "reset_in_seconds": 0,
                "reset_time": "1970-01-01T00:00:00Z",
            },
            "gemini-5h": {
                "remaining_fraction": 0.97,
                "reset_in_seconds": 12000,
                "reset_time": future_5h,
            },
            "gemini-weekly": {
                "remaining_fraction": 0.85,
                "reset_in_seconds": 475200,
                "reset_time": future_wk,
            },
        } if quota is None else quota,
        "sandbox": {"enabled": False},
        "terminal_width": 200,
    }
    if extra:
        payload.update(extra)
    return payload


def extract_quota_segment(rendered: str) -> str:
    plain = status.strip_ansi(rendered)
    return next((seg.strip() for seg in plain.replace("\n", "│").split("│") if "⬡" in seg), "")


class QuotaTrackingTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(status, "read_json_file", return_value={})
        patch.start()
        self.addCleanup(patch.stop)

    def test_standard_gemini_models_use_gemini_5h_and_weekly(self):
        for model in (
            "Gemini 4 Neon (High)",
            "Gemini 4 Argon (Medium)",
            "Gemini 4 Hydrogen (High)",
            "Gemini 4 Carbon (High)",
            "Gemini 3.1 Pro (High)",
            "Orchestrator (Neon)",
            "Gemini Pro3",
        ):
            with self.subTest(model=model):
                d = make_payload(model=model)
                q = status.load_quota_for_model(model, d)
                self.assertEqual(q["source"], "payload")
                self.assertAlmostEqual(q["5h"]["remaining_percentage"], 97.0)
                self.assertAlmostEqual(q["weekly"]["remaining_percentage"], 85.0)
                seg = extract_quota_segment(status.render(d))
                self.assertIn("⬡ 5h: 97%", seg)
                self.assertIn("Wk: 85%", seg)
                self.assertNotIn("(now)", seg)

    def test_third_party_models_use_3p_and_hide_epoch_zero_reset(self):
        for model in (
            "Claude Opus 4.6 (Thinking)",
            "Claude Sonnet 4.6 (Thinking)",
            "Claude Haiku 4.5",
            "GPT-OSS 120B (Medium)",
            "GPT-5",
            "o1-preview",
            "o3-mini",
            "o4-mini",
        ):
            with self.subTest(model=model):
                d = make_payload(model=model)
                q = status.load_quota_for_model(model, d)
                self.assertEqual(q["source"], "payload")
                self.assertAlmostEqual(q["5h"]["remaining_percentage"], 100.0)
                self.assertAlmostEqual(q["weekly"]["remaining_percentage"], 100.0)
                self.assertEqual(q["5h"]["refreshes_in"], "")
                self.assertEqual(q["weekly"]["refreshes_in"], "")
                seg = extract_quota_segment(status.render(d))
                self.assertEqual(seg, "⬡ 5h: 100% · Wk: 100%")

    def test_active_3p_bucket_shows_percentages_and_reset_countdown(self):
        future_5h = (datetime.now(timezone.utc) + timedelta(hours=2, minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ")
        future_wk = (datetime.now(timezone.utc) + timedelta(days=3, hours=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
        d = make_payload(
            model="Claude Opus 4.6 (Thinking)",
            quota={
                "3p-5h": {"remaining_fraction": 0.42, "reset_time": future_5h},
                "3p-weekly": {"remaining_fraction": 0.65, "reset_time": future_wk},
                "gemini-5h": {"remaining_fraction": 0.99, "reset_time": future_5h},
                "gemini-weekly": {"remaining_fraction": 0.99, "reset_time": future_wk},
            },
        )
        seg = extract_quota_segment(status.render(d))
        self.assertIn("⬡ 5h: 42%", seg)
        self.assertIn("Wk: 65%", seg)
        self.assertIn("2h", seg)
        self.assertIn("3d", seg)

    def test_dedicated_argon_bucket_used_when_present_without_affecting_neon(self):
        future_wk = (datetime.now(timezone.utc) + timedelta(days=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
        quota = make_payload()["quota"]
        quota["gemini-argon-wtu-weekly"] = {
            "remaining_fraction": 0.55,
            "reset_time": future_wk,
        }

        d_argon = make_payload(model="Gemini 4 Argon (Medium)", quota=copy.deepcopy(quota))
        q_argon = status.load_quota_for_model("Gemini 4 Argon (Medium)", d_argon)
        self.assertIsNone(q_argon["5h"])
        self.assertAlmostEqual(q_argon["weekly"]["remaining_percentage"], 55.0)
        self.assertIn("⬡ Wk: 55%", extract_quota_segment(status.render(d_argon)))

        d_neon = make_payload(model="Gemini 4 Neon (High)", quota=copy.deepcopy(quota))
        q_neon = status.load_quota_for_model("Gemini 4 Neon (High)", d_neon)
        self.assertAlmostEqual(q_neon["5h"]["remaining_percentage"], 97.0)
        self.assertAlmostEqual(q_neon["weekly"]["remaining_percentage"], 85.0)

    def test_dedicated_argon_5h_and_weekly_both_supported(self):
        future_5h = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        future_wk = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        quota = make_payload()["quota"]
        quota["gemini-argon-5h"] = {"remaining_fraction": 0.30, "reset_time": future_5h}
        quota["gemini-argon-wtu-weekly"] = {"remaining_fraction": 0.60, "reset_time": future_wk}

        d = make_payload(model="Gemini 4 Argon (High)", quota=quota)
        q = status.load_quota_for_model("Gemini 4 Argon (High)", d)
        self.assertAlmostEqual(q["5h"]["remaining_percentage"], 30.0)
        self.assertAlmostEqual(q["weekly"]["remaining_percentage"], 60.0)

    def test_no_cross_family_fallback_when_3p_missing(self):
        future_wk = (datetime.now(timezone.utc) + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        d = make_payload(
            model="Claude Opus 4.6 (Thinking)",
            quota={"gemini-weekly": {"remaining_fraction": 0.90, "reset_time": future_wk}},
        )
        q = status.load_quota_for_model("Claude Opus 4.6 (Thinking)", d)
        self.assertEqual(q, {})
        self.assertEqual(extract_quota_segment(status.render(d)), "")

    def test_underscore_model_ids_use_gemini_family(self):
        for model_id in ("gemini_3_pro", "vendor_ORCHESTRATOR_default"):
            with self.subTest(model_id=model_id):
                data = make_payload(model={"id": model_id, "display_name": "Primary"})
                segment = extract_quota_segment(status.render(data))
                self.assertIn("5h: 97%", segment)
                self.assertIn("Wk: 85%", segment)
        data = make_payload(model={"id": "nongemini_3_pro", "display_name": "Primary"})
        self.assertEqual(extract_quota_segment(status.render(data)), "")

    def test_relative_reset_counts_down_from_payload_arrival(self):
        data = make_payload(quota={"gemini-5h": {"remaining_fraction": 1, "reset_in_seconds": 61}})
        for elapsed, expected in ((0, "2m"), (1, "1m"), (61, "now")):
            self.assertIn(f"({expected})", status.render(data, elapsed_seconds=elapsed))

    def test_model_id_used_when_display_name_is_generic(self):
        d = make_payload(
            model={"id": "claude-opus-4-6", "display_name": "Primary Assistant"},
        )
        seg = extract_quota_segment(status.render(d))
        self.assertEqual(seg, "⬡ 5h: 100% · Wk: 100%")

    def test_disabled_buckets_and_remaining_amount(self):
        d_disabled = make_payload(
            model="Gemini 4 Neon (High)",
            quota={
                "gemini-5h": {"remaining_fraction": 0, "disabled": True},
                "gemini-weekly": {"remaining_fraction": 0, "disabled": True},
            },
        )
        self.assertEqual(extract_quota_segment(status.render(d_disabled)), "⬡ Quota: disabled")

        d_amount = make_payload(
            model="Gemini 4 Neon (High)",
            quota={
                "gemini-5h": {"remaining_amount": 120, "reset_in_seconds": 3600},
                "gemini-weekly": {"remaining_amount": 500, "reset_in_seconds": 86400},
            },
        )
        self.assertEqual(extract_quota_segment(status.render(d_amount)), "⬡ 5h: 120 (1h) · Wk: 500 (1d)")

    def test_disabled_dedicated_quota_and_unknown_windows(self):
        for key in ("gemini-argon-5h", "argon-5h"):
            d = make_payload(model="Gemini Argon")
            d["quota"][key] = {"disabled": True}
            self.assertIn("Quota: disabled", status.render(d))
        for key in ("gemini-argon-25hour", "gemini-new-5h", "arbitrary-weekly"):
            d = make_payload(model="Gemini Argon", quota={key: {"remaining_fraction": 1}})
            self.assertEqual(extract_quota_segment(status.render(d)), "")
        d = make_payload(model="Octopus")
        self.assertEqual(extract_quota_segment(status.render(d)), "")

    def test_null_fields_do_not_crash_render(self):
        d = make_payload(
            model=None,
            quota={
                "gemini-5h": {"remaining_fraction": None, "reset_time": None, "reset_in_seconds": None},
                "gemini-weekly": {"remaining_fraction": 0.75, "reset_in_seconds": 7200},
            },
            extra={"context_window": None, "sandbox": None, "agent_state": None},
        )
        rendered = status.strip_ansi(status.render(d))
        self.assertIn("AGY", rendered)
        self.assertNotIn("⬡", rendered)
        self.assertNotIn("Context", rendered)

    def test_alternative_window_key_names(self):
        d = make_payload(
            model="Gemini 4 Neon (High)",
            quota={
                "gemini-five-hour": {"remaining_fraction": 0.80, "reset_in_seconds": 3600},
                "gemini-seven-day": {"remaining_fraction": 0.90, "reset_in_seconds": 172800},
            },
        )
        seg = extract_quota_segment(status.render(d))
        self.assertEqual(seg, "⬡ 5h: 80% (1h) · Wk: 90% (2d)")

    def test_past_real_reset_time_still_shows_now(self):
        just_passed = (datetime.now(timezone.utc) - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        d = make_payload(
            model="Gemini 4 Neon (High)",
            quota={"gemini-5h": {"remaining_fraction": 0.0, "reset_time": just_passed}},
        )
        self.assertEqual(extract_quota_segment(status.render(d)), "⬡ 5h: 0% (now)")


class RenderTests(unittest.TestCase):
    def test_segments_order_and_priority(self):
        data = make_payload(extra={
            "terminal_width": 300, "tool_confirmation_pending": True, "agent_state": "thinking",
            "model": {"display_name": "Gemini", "effort": "high"}, "cycle_mode": "plan",
            "vim": {"mode": "VISUAL LINE"}, "vcs": {"type": "git", "branch": "main", "dirty": True},
            "sandbox": {"enabled": True}, "subagents": [{"status": "running"}, {"status": "completed"}],
            "task_count": 2, "artifact_count": 3, "cost": {"total_usd": 0.421, "subagent_usd": 0.2},
        })
        styled = status.render(data)
        self.assertIn(status.CYAN + "Thinking", styled)
        plain = status.strip_ansi(styled)
        ordered = ["Confirm tool", "Gemini (high)", "Thinking", "plan", "VISUAL LINE", "/tmp",
                   "main*", "[sandbox]", "Context 92%", "⬡ 5h", "Agents 1 · Tasks 2", "↑34k",
                   "Artifacts 3", "≈$0.42"]
        self.assertEqual(sorted(ordered, key=plain.index), ordered)
        data["terminal_width"] = 20
        plain = status.strip_ansi(status.render(data))
        self.assertTrue(plain.startswith("Confirm tool"))
        self.assertIn("35k tok", plain)
        for missing in ("↑", "Artifacts", "≈$"):
            self.assertNotIn(missing, plain)

    def test_missing_and_zero_values(self):
        for model in ({}, {"model": None}):
            self.assertEqual(status.strip_ansi(status.render(model)), "AGY │ Idle")
        data = {"context_window": {"remaining_percentage": 0, "total_input_tokens": 0},
                "model": {"display_name": "Neon (High)", "effort": "high"},
                "terminal_width": 200, "task_count": 0, "cost": {"total_usd": 0}}
        plain = status.strip_ansi(status.render(data))
        self.assertEqual(plain.lower().count("high"), 1)
        for value in ("Context 0%", "0 tok", "≈$0.00"):
            self.assertIn(value, plain)
        self.assertNotIn("Tasks", plain)

    def test_vcs_fields(self):
        for kind in ("git", "hg", "jj"):
            for dirty in (True, False, None, "yes"):
                vcs = {"type": kind, "dirty": dirty}
                plain = status.strip_ansi(status.render({"vcs": vcs}))
                self.assertIn(" " + kind, plain)
                self.assertEqual("*" in plain, dirty is True)
        self.assertNotIn("", status.render({}))

    def test_no_process_or_network_for_missing_data(self):
        with mock.patch("subprocess.Popen", side_effect=AssertionError), \
             mock.patch("socket.socket", side_effect=AssertionError), \
             mock.patch.object(status, "read_json_file", return_value={}):
            for model, quotas in (("Gemini", {}), ("Unknown", {"gemini-5h": {"remaining_fraction": 1}}),
                                  ("Gemini", {"gemini-fortnight": {"remaining_fraction": 1}})):
                output = status.render(make_payload(model, quotas, {"vcs": {"type": "git"}}))
                self.assertNotIn("⬡", output)

    def test_path_component_boundaries(self):
        home = os.path.expanduser("~")
        self.assertEqual(status.display_path(home, 200), "~")
        self.assertEqual(status.display_path(os.path.join(home, "a"), 200), os.path.join("~", "a"))
        self.assertEqual(status.display_path(home + "2", 200), home + "2")

    def test_cell_width_truncation_and_untrusted_controls(self):
        self.assertEqual(status.visible_length(status.BOLD + "Ａ中e\u0301" + status.RESET), 5)
        for width in (1, 8, 12, 32, 80, 100):
            data = {"terminal_width": width, "tool_confirmation_pending": True,
                    "model": {"display_name": "测\x1b[31m试\x1b]2;SECRET\x07" * 50},
                    "cwd": "/very/" + "宽" * 100, "vcs": {"branch": "main\n\t\x07"}}
            rows = status.strip_ansi(status.render(data)).split("\n")
            self.assertTrue(all(status.visible_length(row) <= width for row in rows))
            self.assertTrue("".join(rows).startswith("Confirm tool"))
            self.assertNotIn("SECRET", "".join(rows))
            self.assertNotIn("\x07", "".join(rows))


class StreamTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = {**os.environ, "AGY_STATUS_DEBUG": "0", "AGY_STATUS_STATE": str(self.root / "state"),
                    "AGY_STATUS_DEBUG_FILE": str(self.root / "debug"), "AGY_QUOTA_CACHE": str(self.root / "cache")}
        self.command = [sys.executable, Path(status.__file__)]

    @unittest.skipIf(os.name == "nt", "select on pipe descriptors is POSIX-only")
    def test_flush_before_eof(self):
        with subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=self.env) as child:
            try:
                child.stdin.write(b'{"agent_state":"initializing"}')
                child.stdin.flush()
                self.assertTrue(select.select([child.stdout], [], [], 3)[0])
                self.assertIn(b"Initializing", child.stdout.readline())
                child.stdin.close()
                self.assertEqual(child.wait(timeout=3), 0)
            finally:
                if child.poll() is None:
                    child.kill()

    def test_open_idle_pipe_picks_up_new_then_expired_snapshot(self):
        env = {**self.env, "AGY_STATUS_REFRESH_SECONDS": "0.05", "AGY_QUOTA_MAX_AGE_SECONDS": "1"}
        with subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env) as child:
            lines = queue.Queue()

            def collect():
                for line in child.stdout:
                    lines.put(line)

            reader = threading.Thread(target=collect, daemon=True)
            reader.start()

            def wait_for_line(predicate):
                deadline = time.monotonic() + 4
                while True:
                    line = lines.get(timeout=max(0, deadline - time.monotonic()))
                    if predicate(line):
                        return line
                    self.assertLess(time.monotonic(), deadline, "expected refresh did not arrive")

            try:
                with self.assertRaises(queue.Empty):
                    lines.get(timeout=0.15)
                child.stdin.write(b'{"model":"Gemini","email":"user","terminal_width":200}')
                child.stdin.flush()
                self.assertNotIn(b"Quota", lines.get(timeout=3))
                subprocess.run([sys.executable, Path(status.__file__).with_name("agy-quota-cache.py"),
                                "--email", "user"], env=env, input=b"Gemini\n41%", check=True,
                               capture_output=True, timeout=3)
                wait_for_line(lambda line: b"Quota: 41%" in line)
                wait_for_line(lambda line: b"Gemini" in line and b"Quota" not in line)
            finally:
                child.stdin.close()
                try:
                    child.wait(timeout=3)
                finally:
                    if child.poll() is None:
                        child.kill()
                    reader.join(timeout=3)
            self.assertEqual(child.returncode, 0)

    def test_one_shot_eof_does_not_wait_for_refresh(self):
        result = subprocess.run(self.command, env={**self.env, "AGY_STATUS_REFRESH_SECONDS": "60"},
                                input=b"{}", capture_output=True, check=True, timeout=3)
        self.assertEqual(len(result.stdout.splitlines()), 1)
        self.assertIn(b"AGY", result.stdout)

    def test_split_bom_utf8_objects_and_truncated_tail(self):
        payload = '{"model":"测}试"}\r\n{}{"model":'.encode("utf-8-sig")
        chunks = mock.Mock()
        chunks.read1.side_effect = [bytes([b]) for b in payload] + [b""]
        with mock.patch("sys.stdout", new_callable=io.StringIO) as output, mock.patch.object(status, "save_state"), \
             mock.patch.dict(os.environ, {"AGY_STATUS_DEBUG": "0"}):
            status.run(chunks)
        self.assertIn("测}试", output.getvalue())
        self.assertEqual(output.getvalue().count("\n"), 2)

    def test_private_debug_and_summary_only_on_change(self):
        data = {"email": "user@example.com", "plan_tier": "Pro", "conversation_id": "private"}
        def send():
            subprocess.run(self.command, input=json.dumps(data).encode(), env=self.env,
                           capture_output=True, check=True, timeout=3)
        send()
        state = self.root / "state"
        self.assertEqual(status.read_json_file(state), {"email": data["email"], "plan_tier": "Pro"})
        self.assertFalse((self.root / "debug").exists())
        os.utime(state, (1, 1))
        data["model"] = "Gemini"
        self.env["AGY_STATUS_DEBUG"] = "1"
        send()
        self.assertEqual(state.stat().st_mtime, 1)
        debug = self.root / "debug"
        self.assertEqual(status.read_json_file(debug), data)
        if os.name != "nt":
            for path in (debug, state):
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        data["email"] = "other@example.com"
        send()
        self.assertEqual(status.read_json_file(state)["email"], data["email"])


if __name__ == "__main__":
    unittest.main()
