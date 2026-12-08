"""Shared installation and exact-match removal of the Antigravity status line."""
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile

from status import write_json_atomic

SCRIPTS = ("status.py", "agy-quota-cache.py")
LAUNCHERS = {"py": "py -3", "python": "python"}


def status_command(launcher, script):
    if launcher == "python3":
        return f"python3 {shlex.quote(str(script))}"
    # cmd expands % and (with delayed expansion) ! even inside quotes.
    if any(c in str(script) for c in '%!"\r\n'):
        raise ValueError("Unsupported character in Windows install path.")
    return f'{LAUNCHERS[launcher]} -X utf8 "{script}"'


def backup(source, directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with source.open("rb") as original, tempfile.NamedTemporaryFile(
        dir=directory, prefix=source.name + ".", suffix=".bak", delete=False
    ) as dest:
        shutil.copyfileobj(original, dest)
        return Path(dest.name)


def install_script(name, directory, executable):
    target = directory / name
    temp = None
    try:
        with Path(__file__).with_name(name).open("rb") as source, tempfile.NamedTemporaryFile(
            dir=directory, delete=False
        ) as dest:
            temp = Path(dest.name)
            shutil.copyfileobj(source, dest)
        if executable:
            temp.chmod(0o700)
        os.replace(temp, target)
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def setup(action, launcher, install_dir, settings_path, legacy_script=None):
    unix = launcher == "python3"
    settings_path = settings_path.resolve()
    original_dir = install_dir
    if not unix:
        install_dir = install_dir.resolve()
    app_dir = install_dir if unix else install_dir / "statusline-windows"
    script = app_dir / "status.py"
    exists = settings_path.exists()
    settings = json.loads(settings_path.read_text(encoding="utf-8-sig")) if exists else {}
    if not isinstance(settings, dict):
        raise ValueError("settings.json must contain a JSON object.")
    current = settings.get("statusLine")
    current = current if isinstance(current, dict) else {}
    command = status_command(launcher, script)
    if action == "uninstall":
        if unix:
            owned = (command, f"python3 {script}", f"python3 {legacy_script or script}")
        else:
            owned = [status_command(k, script) for k in LAUNCHERS]
            if original_dir != install_dir:
                # Earlier installs could record the alias spelling. Only accept
                # exact commands that the Windows installer could have emitted.
                old_script = original_dir / "statusline-windows" / "status.py"
                try:
                    owned.extend(status_command(k, old_script) for k in LAUNCHERS)
                except ValueError:
                    pass
        if current.get("type", "command") != "command" or current.get("command") not in owned:
            return "No matching statusLine command. Skipped uninstall."
        del settings["statusLine"]
    else:
        settings["statusLine"] = {**current, "type": "command", "command": command, "enabled": True}

    backups = install_dir / "backups"
    settings_backup = backup(settings_path, backups) if exists else None
    if action == "install":
        app_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        for name in SCRIPTS:
            if unix and (app_dir / name).is_file():
                backup(app_dir / name, backups)
            install_script(name, app_dir, unix)
    write_json_atomic(settings_path, settings)
    if action == "uninstall":
        for name in SCRIPTS:
            (app_dir / name).unlink(missing_ok=True)
    message = f"{action.capitalize()} complete. Restart agy. Settings: {settings_path}"
    if settings_backup:
        message += f"\nSettings backup: {settings_backup}"
    return message


def configured_setup(action, launcher):
    install_dir = Path(os.environ.get("AGY_STATUSLINE_DIR") or Path.home() / ".antigravity")
    settings = Path(os.environ.get("AGY_SETTINGS_FILE") or Path.home() / ".gemini/antigravity-cli/settings.json")
    legacy_dir = os.environ.get("AGY_STATUSLINE_DIR") or str(install_dir)
    return setup(action, launcher, install_dir.expanduser().absolute(), settings.expanduser().absolute(),
                 legacy_script=f"{legacy_dir}/status.py")


if __name__ == "__main__":
    try:
        print(configured_setup(sys.argv[1], "python3"))
    except (ValueError, OSError) as exc:
        sys.exit(f"Setup failed: {exc}")
