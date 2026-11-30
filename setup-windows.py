#!/usr/bin/env python3
"""Install or remove the status line from PowerShell 7 (Python 3.10+)."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile

SCRIPTS = ("status.py", "agy-quota-cache.py")
LAUNCHERS = {"py": "py -3", "python": "python"}


def status_command(launcher, script):
    # agy uses cmd /c. The launcher starts unquoted; the path is one argument.
    # Percent expansions (and delayed expansion of !) are unsafe even in quotes.
    if any(c in str(script) for c in '%!"\r\n'):
        raise ValueError('The install path cannot contain %, !, or double quotes.')
    return f'{LAUNCHERS[launcher]} -X utf8 "{script}"'


def write_settings(path, settings):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        temp.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def setup(action, launcher, install_dir, settings_path):
    app_dir = install_dir / "statusline-windows"
    script = app_dir / "status.py"
    if settings_path.exists():
        settings = json.loads(settings_path.read_text(encoding="utf-8-sig"))
        if not isinstance(settings, dict):
            raise ValueError("settings.json must contain a JSON object.")
    else:
        settings = {}

    if action == "uninstall":
        current = settings.get("statusLine")
        if not isinstance(current, dict) or current.get("type") != "command" or current.get("command") not in {
            status_command(name, script) for name in LAUNCHERS
        }:
            return "No matching Windows statusLine entry; settings left unchanged."
        del settings["statusLine"]
    else:
        command = status_command(launcher, script)
        active = settings.get("statusLine")
        if isinstance(active, dict):
            settings["statusLine"] = {**active, "type": "command", "command": command, "enabled": True}
        else:
            settings["statusLine"] = {"type": "command", "command": command}

    backup = None
    if settings_path.exists():
        backup_dir = install_dir / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        backup = backup_dir / f"settings.windows.{stamp}.json.bak"
        shutil.copy2(settings_path, backup)

    if action == "install":
        app_dir.mkdir(parents=True, exist_ok=True)
        for name in SCRIPTS:
            shutil.copyfile(Path(__file__).with_name(name), app_dir / name)
    write_settings(settings_path, settings)
    if action == "uninstall":
        for name in SCRIPTS:
            (app_dir / name).unlink(missing_ok=True)
    message = f"{action.capitalize()} complete. Restart agy. Settings: {settings_path}"
    if backup is not None:
        message += f"\nSettings backup: {backup}"
    return message


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "uninstall"))
    parser.add_argument("--launcher", choices=LAUNCHERS, default="py")
    args = parser.parse_args()
    if os.name != "nt":
        parser.exit(1, "This setup command is for Windows. Use the shell installer on macOS/Linux.\n")
    if args.action == "install" and not shutil.which(args.launcher):
        parser.exit(1, f"Cannot find {args.launcher} on PATH.\n")
    install_dir = Path(os.environ.get("AGY_STATUSLINE_DIR") or Path.home() / ".antigravity")
    settings_path = Path(os.environ.get("AGY_SETTINGS_FILE") or Path.home() / ".gemini" / "antigravity-cli" / "settings.json")
    try:
        print(setup(args.action, args.launcher, install_dir.expanduser().resolve(), settings_path.expanduser().resolve()))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Setup failed: {exc}\n")


if __name__ == "__main__":
    main()
