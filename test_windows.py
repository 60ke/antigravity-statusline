"""Portable tests for the Windows installer and redirected-stdin entry point."""
import json
import os
from pathlib import Path, PureWindowsPath
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import setup_statusline as setup_windows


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

            del active["statusLine"]["type"], active["statusLine"]["enabled"]
            settings.write_text(json.dumps(active), encoding="utf-8")
            setup_windows.setup("uninstall", "py", install_dir, settings)
            self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), {"unrelated": "中文"})
            self.assertFalse(installed.exists())
            self.assertEqual(len(list((install_dir / "backups").glob("*.bak"))), 2)

    def test_alternate_launcher_and_incompatible_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = root / "settings.json"
            setup_windows.setup("install", "python", root, settings)
            active = json.loads(settings.read_text())
            self.assertTrue(active["statusLine"]["enabled"])
            self.assertTrue(active["statusLine"]["command"].startswith("python -X utf8 "))
            active["statusLine"]["type"] = "other"
            settings.write_text(json.dumps(active))
            setup_windows.setup("uninstall", "py", root, settings)
            self.assertEqual(json.loads(settings.read_text()), active)
            self.assertFalse((root / "backups").exists())
            del active["statusLine"]["type"]
            settings.write_text(json.dumps(active))
            setup_windows.setup("uninstall", "py", root, settings)
            self.assertEqual(json.loads(settings.read_text()), {})
            backup, = (root / "backups").glob("*.bak")
            self.assertEqual(json.loads(backup.read_text()), active)
            if os.name != "nt":
                self.assertEqual(backup.stat().st_mode & 0o777, 0o600)

    def test_configured_windows_directory_and_linked_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            real_dir = root / "scripts"
            real_dir.mkdir()
            alias = root / "alias"
            target = root / "actual-settings.json"
            target.write_text('{"theme":"dark"}')
            settings = root / "settings.json"
            try:
                alias.symlink_to(real_dir, target_is_directory=True)
                settings.symlink_to(target.name)
            except OSError as exc:
                if os.name == "nt" and getattr(exc, "winerror", None) == 1314:
                    self.skipTest("Windows symlink creation requires Developer Mode or elevation")
                raise
            with mock.patch.dict(os.environ, {"AGY_STATUSLINE_DIR": str(alias), "AGY_SETTINGS_FILE": str(settings)}):
                setup_windows.configured_setup("install", "py")
                script = real_dir / "statusline-windows" / "status.py"
                self.assertEqual(json.loads(target.read_text())["statusLine"]["command"],
                                 setup_windows.status_command("py", script))
                self.assertTrue(settings.is_symlink())
                os.environ["AGY_STATUSLINE_DIR"] = str(real_dir)
                setup_windows.configured_setup("uninstall", "py")
            self.assertTrue(settings.is_symlink())
            self.assertEqual(json.loads(target.read_text()), {"theme": "dark"})
            self.assertFalse(script.exists())

            with mock.patch.dict(os.environ, {"AGY_STATUSLINE_DIR": str(alias), "AGY_SETTINGS_FILE": str(settings)}):
                setup_windows.configured_setup("install", "python")
                active = json.loads(target.read_text())
                old_script = alias / "statusline-windows" / "status.py"
                active["statusLine"]["command"] = setup_windows.status_command("python", old_script)
                target.write_text(json.dumps(active))
                setup_windows.configured_setup("uninstall", "py")
            self.assertTrue(settings.is_symlink())
            self.assertEqual(json.loads(target.read_text()), {"theme": "dark"})
            self.assertFalse(script.exists())

    def test_status_reads_consecutive_utf8_objects_from_pipe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {
                **os.environ,
                "AGY_STATUS_DEBUG": "0",
                "AGY_QUOTA_CACHE": str(root / "quota.json"),
                "AGY_STATUS_STATE": str(root / "state.json"),
                "AGY_STATUS_DEBUG_FILE": str(root / "debug.json"),
            }
            payloads = '{"model":{"display_name":"测试 One"}}\r\n{"model":{"display_name":"Test Two"}}'
            result = subprocess.run(
                [sys.executable, Path(__file__).with_name("status.py")],
                input=payloads.encode("utf-8-sig"), capture_output=True, env=env, timeout=10, check=True,
            )
            output = result.stdout.decode("utf-8")
            self.assertIn("测试 One", output)
            self.assertIn("Test Two", output)
            self.assertEqual(json.loads((root / "state.json").read_text(encoding="utf-8")), {"email": "", "plan_tier": ""})
            self.assertFalse((root / "debug.json").exists())
