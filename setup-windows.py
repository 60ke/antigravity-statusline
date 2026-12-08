#!/usr/bin/env python3
"""Install or remove the status line from PowerShell 7 (Python 3.10+)."""

import argparse
import os
import shutil

from setup_statusline import LAUNCHERS, configured_setup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "uninstall"))
    parser.add_argument("--launcher", choices=LAUNCHERS, default="py")
    args = parser.parse_args()
    if os.name != "nt":
        parser.exit(1, "This setup command is for Windows. Use the shell installer on macOS/Linux.\n")
    if args.action == "install" and not shutil.which(args.launcher):
        parser.exit(1, f"Cannot find {args.launcher} on PATH.\n")
    try:
        print(configured_setup(args.action, args.launcher))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Setup failed: {exc}\n")


if __name__ == "__main__":
    main()
