"""Keep help and diagnostic commands usable on machines without GTK."""

import argparse
from pathlib import Path
import runpy
import sys

from . import __version__

MAINTENANCE = {"configure-system", "remove-system", "sync-desktop"}


def main() -> int:
    # The native package manager installs the printer. The menu passes through
    # URIs exactly as it would to ChatGPT, without treating them as CLI options.
    if sys.argv[1:2] in (["--desktop-entry"], ["queue"]):
        from .legacy import migrate

        migrate()
    if sys.argv[1:2] == ["--desktop-entry"]:
        from . import bridge

        try:
            return bridge.start_chatgpt(sys.argv[2:])
        except (OSError, RuntimeError) as error:
            print(f"ChatGPT print support: {error}", file=sys.stderr)
            return 1
    if sys.argv[1:2] and sys.argv[1] in MAINTENANCE | {"setup", "doctor"}:
        helper = Path(__file__).resolve().parent.parent / "gpt-printer-setup.py"
        runpy.run_path(str(helper), run_name="__main__")
        return 0
    parser = argparse.ArgumentParser(
        prog="gpt-printer", description="Print documents to ChatGPT Desktop."
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    commands = parser.add_subparsers(required=True, dest="command")
    for name, description in {
        "doctor": "Check this installation without making changes",
        "probe": "Check for a compatible signed-in desktop window",
        "open": "Preview a PDF or image without CUPS",
        "queue": "Review pending print jobs",
        "clean": "Remove retained documents and pending jobs",
    }.items():
        cmd = commands.add_parser(name, help=description)
        if name == "open":
            cmd.add_argument("file", metavar="FILE")
        if name == "clean":
            cmd.add_argument("--yes", action="store_true", help="Skip confirmation")
    args = parser.parse_args()
    if args.command == "probe":
        from . import bridge

        try:
            if not bridge.status()["ready"]:
                raise RuntimeError(
                    "Open a signed-in ChatGPT window from the applications menu."
                )
            print("ChatGPT desktop integration ready.")
            return 0
        except (OSError, RuntimeError) as error:
            print(f"gpt-printer: {error}", file=sys.stderr)
            return 1
    from . import gui

    return gui.main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
