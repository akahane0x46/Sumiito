"""Choose a sensible double-click default while keeping the MCP stdio entry point."""

import sys
from pathlib import Path

from sumiito.cli import main

if __name__ == "__main__":
    desktop = (Path(sys._MEIPASS) / "sumiito" / "static" / "index.html").is_file()
    args = sys.argv[1:] or ["gui" if desktop else "cli"]
    if args == ["licenses"]:
        root = Path(sys._MEIPASS) / "notices"
        if not root.is_dir():
            root = Path(sys.executable).parent
        sys.stdout.reconfigure(encoding="utf-8")
        for name in ("LICENSE", "THIRD-PARTY-NOTICES.txt"):
            print((root / name).read_text(encoding="utf-8"))
        raise SystemExit(0)
    if not desktop and args[0] == "gui":
        raise SystemExit(
            "This package contains the CLI only. Use the sumiito-gui package for the desktop."
        )
    raise SystemExit(main(args))
