"""Validate local links and public CLI examples without contacting external sites."""

from pathlib import Path
import re
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
help_text = subprocess.check_output(
    [sys.executable, "-m", "gpt_printer", "--help"], text=True, cwd=root
)
for path in [root / "README.md", *sorted((root / "docs").glob("*.md"))]:
    text = path.read_text(encoding="utf-8")
    for link in re.findall(r"\]\(([^ )]+)\)", text):
        if link.startswith(("https://", "#")):
            continue
        target = path.parent / link.partition("#")[0]
        if not target.exists():
            sys.exit(f"{path.name} has a broken link to {link}")
    for command in re.findall(r"(?:^|`)gpt-printer (\w+)", text, re.M):
        if command not in help_text:
            sys.exit(f"{path.name} refers to unknown command {command}")
