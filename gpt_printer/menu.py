"""Mirror the vendor desktop entry by ID, without changing the vendor package."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

VENDOR = Path("/usr/share/applications/chatgpt.desktop")
OVERLAY = Path("/usr/local/share/applications/chatgpt.desktop")
BINARY = Path("/usr/bin/chatgpt")
MARKER = "# Managed by gpt-printer: "
BRIDGE = "/usr/bin/gpt-printer --desktop-entry"


def _render(source: str) -> str:
    """Preserve translations, actions and file/URI handling. Only wrap the main Exec."""
    lines = source.splitlines()
    section = ""
    target = None
    for i, line in enumerate(lines):
        if line.startswith("["):
            section = line.strip()
        elif section == "[Desktop Entry]":
            if line.strip() == "DBusActivatable=true":
                return ""
            if line.startswith("Exec="):
                if target is not None:
                    return ""
                match = re.fullmatch(
                    r"Exec=(?:/usr/bin/)?chatgpt(\s+%[uUfF])?\s*", line
                )
                if not match:
                    return ""
                target = i
                lines[i] = "Exec=" + BRIDGE + (match[1] or "")
    if target is None:
        return ""
    payload = "\n".join(lines) + "\n"
    return MARKER + hashlib.sha256(payload.encode()).hexdigest() + "\n" + payload


def _owned(text: str) -> bool:
    header, _, payload = text.partition("\n")
    return header == MARKER + hashlib.sha256(payload.encode()).hexdigest()


def sync(*, remove: bool = False) -> None:
    """Only replace our own unchanged overlay. Fall back to the vendor on changes."""
    current = None
    if OVERLAY.is_symlink() or OVERLAY.exists():
        if OVERLAY.is_symlink() or not OVERLAY.is_file():
            print(f"Preserving existing menu entry at {OVERLAY}.", file=sys.stderr)
            return
        current = OVERLAY.read_text(encoding="utf-8")
        if not _owned(current):
            print(f"Preserving custom menu entry at {OVERLAY}.", file=sys.stderr)
            return
    content = ""
    if not remove and VENDOR.is_file() and os.access(BINARY, os.X_OK):
        content = _render(VENDOR.read_text(encoding="utf-8"))
        if not content:
            print(
                "Unsupported ChatGPT launcher. Keeping the official entry.",
                file=sys.stderr,
            )
    if content:
        if current == content:
            return
        OVERLAY.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=OVERLAY.parent, mode="w", encoding="utf-8", delete=False
        ) as temp:
            path = Path(temp.name)
            try:
                temp.write(content)
                temp.flush()
                os.fchmod(temp.fileno(), 0o644)
                if current is None:
                    # Never clobber an entry created concurrently by an administrator.
                    os.link(path, OVERLAY)
                else:
                    path.replace(OVERLAY)
            finally:
                path.unlink(missing_ok=True)
    elif current is not None:
        OVERLAY.unlink()
    else:
        return
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(OVERLAY.parent)], timeout=15)
