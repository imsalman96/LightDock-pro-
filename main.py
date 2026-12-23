"""Docklight Scripting (Unlimited Edition) — CLI & GUI Entry Point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from docklight.ui.main_window import DocklightMainWindow


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Docklight Scripting V2.4 — Unlimited Edition")
    parser.add_argument("-r", "--run", action="store_true", help="Run script immediately and exit on completion")
    parser.add_argument("-m", "--minimized", action="store_true", help="Start minimized")
    parser.add_argument("-i", "--invisible", action="store_true", help="Invisible operation (no main window)")
    parser.add_argument("files", nargs="*", help="Optional .ptp project and/or .pts/.py script file(s)")
    args = parser.parse_args(argv)

    app = QApplication(sys.argv)
    app.setApplicationName("Docklight Scripting Unlimited")

    win = DocklightMainWindow(close_on_script_end=bool(args.run))

    for f in args.files:
        p = Path(f)
        ext = p.suffix.lower()
        if ext in (".ptp", ".dtp", ".json"):
            win.load_project_file(str(p))
        elif ext in (".pts", ".vbs", ".py"):
            win.load_script_file(str(p))

    if args.invisible:
        pass  # Keep window hidden
    elif args.minimized:
        win.showMinimized()
    else:
        win.show()

    if args.run and win.script_edit.toPlainText().strip():
        win.run_or_continue_script()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
