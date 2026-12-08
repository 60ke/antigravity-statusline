"""Exercise the shell installers in an isolated home directory."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


@unittest.skipIf(os.name == "nt", "Unix shell installer")
class UnixSetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.directory = root / "AGY's 空间"
        self.settings = root / "settings.json"
        self.env = {**os.environ, "HOME": str(root), "AGY_STATUSLINE_DIR": str(self.directory),
                    "AGY_SETTINGS_FILE": str(self.settings), "AGY_STATUS_STATE": str(root / "state"),
                    "AGY_QUOTA_CACHE": str(root / "quota"), "AGY_STATUS_DEBUG": "0"}

    def invoke(self, action, check=True):
        return subprocess.run([Path(__file__).with_name(action + ".sh")], env=self.env,
                              capture_output=True, check=check, timeout=5)

    def test_install_repeat_normalization_and_uninstall(self):
        original = {"outside": "keep", "statusLine": {"padding": 2, "stack_with_default": True,
                                                     "enabled": False, "custom": "keep"}}
        self.settings.write_text(json.dumps(original))
        self.invoke("install")
        active = json.loads(self.settings.read_text())
        cmd = active["statusLine"]["command"]
        self.assertEqual(shlex.split(cmd), ["python3", str(self.directory / "status.py")])
        result = subprocess.run(cmd, shell=True, input=b"{}", env=self.env, capture_output=True, check=True)
        self.assertIn(b"AGY", result.stdout)
        self.assertEqual(active["statusLine"], {**original["statusLine"], "type": "command",
                                               "enabled": True, "command": cmd})
        self.invoke("install")
        del active["statusLine"]["type"], active["statusLine"]["enabled"]
        self.settings.write_text(json.dumps(active))
        self.invoke("uninstall")
        self.assertEqual(json.loads(self.settings.read_text()), {"outside": "keep"})
        self.assertFalse((self.directory / "status.py").exists())
        backups = list((self.directory / "backups").glob("*.bak"))
        self.assertEqual(len(backups), 5)
        for path in [self.settings, *backups]:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_unrelated_commands_are_untouched_and_legacy_matches(self):
        self.invoke("install")
        script = self.directory / "status.py"
        legacy = f"python3 {script}"
        for command in (legacy + " --mine", "other .antigravity/status.py", "echo " + legacy):
            contents = json.dumps({"statusLine": {"command": command}})
            self.settings.write_text(contents)
            self.invoke("uninstall")
            self.assertEqual(self.settings.read_text(), contents)
            self.assertTrue(script.exists())
        self.settings.write_text(json.dumps({"statusLine": {"command": legacy}}))
        self.invoke("uninstall")
        self.assertFalse(script.exists())
        self.assertEqual(json.loads(self.settings.read_text()), {})

    def test_invalid_settings_do_not_overwrite_scripts(self):
        self.directory.mkdir()
        script = self.directory / "status.py"
        script.write_text("previous version")
        for contents in ("{", "[]", "null"):
            self.settings.write_text(contents)
            self.assertNotEqual(self.invoke("install", check=False).returncode, 0)
            self.assertEqual(self.settings.read_text(), contents)
            self.assertEqual(script.read_text(), "previous version")
            self.assertFalse((self.directory / "backups").exists())
