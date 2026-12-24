"""Read interactive thread metadata over the bundled Codex JSON-lines protocol."""

import json
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import time

from . import __version__

UUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")


def executable() -> str:
    launcher = Path(shutil.which("chatgpt") or "/usr/bin/chatgpt").resolve()
    for root in (launcher.parent, Path("/usr/lib/chatgpt"), Path("/opt/ChatGPT")):
        bundled = root / "resources/codex"
        if bundled.is_file():
            return str(bundled)
    return shutil.which("codex") or "codex"


def _list(process, search):
    request_id = 0
    buf = bytearray()
    deadline = time.monotonic() + 12

    def request(method, params, notify=False):
        nonlocal request_id
        msg = {"method": method, "params": params}
        if not notify:
            request_id += 1
            msg["id"] = request_id
        process.stdin.write(json.dumps(msg).encode() + b"\n")
        process.stdin.flush()
        if notify:
            return
        while time.monotonic() < deadline:
            end = buf.find(b"\n")
            if end < 0:
                if not select.select(
                    [process.stdout], [], [], max(0, deadline - time.monotonic())
                )[0]:
                    break
                part = os.read(process.stdout.fileno(), 65536)
                if not part or len(buf) > 16_000_000:
                    break
                buf.extend(part)
                continue
            reply = json.loads(buf[:end])
            del buf[: end + 1]
            if reply.get("id") == request_id:
                if "error" in reply:
                    raise RuntimeError("Codex could not list local conversations.")
                return reply["result"]
        raise RuntimeError("No thread list received from Codex.")

    request(
        "initialize",
        {
            "clientInfo": {
                "name": "gpt-printer",
                "version": __version__,
                "title": "gpt-printer",
            }
        },
    )
    request("initialized", {}, True)
    cursor = None
    results = []
    while True:
        page = request(
            "thread/list",
            {
                "sourceKinds": ["vscode", "cli", "appServer"],
                "sortKey": "updated_at",
                "archived": False,
                "useStateDbOnly": True,
                "limit": 100,
                "cursor": cursor,
            },
        )
        for t in page["data"]:
            if not UUID.fullmatch(t["id"]):
                continue
            title = t.get("name") or t.get("title") or t.get("preview") or "Untitled"
            project = Path(t.get("cwd") or "").name
            if search.casefold() in f"{title} {project}".casefold():
                results.append(
                    dict(
                        id=t["id"], title=" ".join(title.split())[:140], project=project
                    )
                )
        cursor = page.get("nextCursor")
        if not cursor or len(results) >= 200:
            return results[:200]


def threads(search: str) -> list[dict]:
    # 'app-server proxy' is a raw socket proxy, not a JSON-lines server.
    # A separate stdio session can list the same local state without resuming a thread.
    try:
        with subprocess.Popen(
            [executable(), "app-server", "--stdio"],
            stdin=-1,
            stdout=-1,
            stderr=subprocess.DEVNULL,
        ) as child:
            try:
                return _list(child, search)
            finally:
                child.terminate()
                try:
                    child.wait(2)
                except subprocess.TimeoutExpired:
                    child.kill()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(
            "Could not read local conversations. Check your Codex installation."
        ) from exc
