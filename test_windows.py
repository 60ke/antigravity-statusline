"""Portable tests for the Windows installer and redirected-stdin entry point."""
import importlib.util
import json
import os
from pathlib import Path, PureWindowsPath
import subprocess
import sys
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("setup_windows", Path(__file__).with_name("setup-windows.py"))
setup_windows = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup_windows)


class WindowsSetupTests(unittest.TestCase):
    def test_cmd_command_quotes_spaces_and_unicode(self):
        script = PureWindowsPath(r"C:\Users\示例 User\A & B\status.py")
        self.assertEqual(setup_windows.status_command("py", script), f'py -3 -X utf8 "{script}"')
        for char in "%!":
            with self.assertRaises(ValueError):
                setup_windows.status_command("py", PureWindowsPath(r"C:\Users") / f"user{char}" / "status.py")

    def test_install_and_uninstall_preserve_unrelated_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "User With Spaces"
            settings = root / "settings.json"
            original = {"unrelated": "中文", "statusLine": {"type": "command", "command": "custom", "padding": 2}}
            settings.write_text(json.dumps(original), encoding="utf-8-sig")
            setup_windows.setup("install", "py", install_dir, settings)
            active = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual(active["unrelated"], "中文")
            self.assertEqual(active["statusLine"]["padding"], 2)
            installed = install_dir / "statusline-windows" / "status.py"
            self.assertTrue(installed.is_file())
            self.assertIn(f'"{installed}"', active["statusLine"]["command"])
            backups = list((install_dir / "backups").glob("*.bak"))
            self.assertEqual(json.loads(backups[0].read_text(encoding="utf-8-sig")), original)

            settings.write_text(json.dumps(original), encoding="utf-8")
            setup_windows.setup("uninstall", "py", install_dir, settings)
            self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), original)
            self.assertTrue(installed.is_file())

            settings.write_text(json.dumps(active), encoding="utf-8")
            setup_windows.setup("uninstall", "py", install_dir, settings)
            self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), {"unrelated": "中文"})
            self.assertFalse(installed.exists())
            self.assertEqual(len(list((install_dir / "backups").glob("*.bak"))), 2)

    def test_status_reads_consecutive_utf8_objects_from_pipe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {
                **os.environ,
                "AGY_QUOTA_CACHE": str(root / "quota.json"),
                "AGY_STATUS_STATE": str(root / "state.json"),
                "AGY_STATUS_DEBUG_FILE": str(root / "debug.json"),
            }
            payloads = '{"model":{"display_name":"测试 One"}}\r\n{"model":{"display_name":"Test Two"}}'
            result = subprocess.run(
                [sys.executable, "-X", "utf8", "-c",
                 "import sys, status; status.find_server_candidates = lambda: []; status.run_windows(sys.stdin.buffer)"],
                input=payloads.encode("utf-8-sig"), capture_output=True, env=env, timeout=10, check=True,
            )
            output = result.stdout.decode("utf-8")
            self.assertIn("测试 One", output)
            self.assertIn("Test Two", output)
            self.assertEqual(json.loads((root / "state.json").read_text(encoding="utf-8"))["model"], "Test Two")
            self.assertFalse((root / "debug.json").exists())
