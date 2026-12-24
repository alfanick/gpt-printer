"""Drive the visible desktop composer using normal app navigation and file controls."""

import json
from pathlib import Path
import re
import subprocess
import time

from .pipe import Pipe
from .threads import UUID

COMPOSER = Path(__file__).with_name("composer.js").read_text(encoding="utf-8")
CHAT = re.compile(r"https://chatgpt\.com/c/([A-Za-z0-9_-]{1,128})/?")
UNCERTAIN = "Submission could not be confirmed. Check ChatGPT before retrying."


def route(destination: str, current: str | None) -> tuple[str, str | None]:
    if destination == "dot":
        return "dot", "codex://dots"
    if destination == "new":
        return "new", "codex://threads/new?mode=chat"
    if destination == "current" and current and current.startswith("chat:"):
        return current, None
    if destination.startswith("thread:") and UUID.fullmatch(destination[7:]):
        return destination, "codex://threads/" + destination[7:]
    if match := CHAT.fullmatch(destination):
        return "chat:" + match[1], destination.rstrip("/")
    raise RuntimeError("Select a valid ChatGPT conversation.")


class Desktop:
    def __init__(self, pipe: Pipe):
        self.pipe = pipe

    def _ui(self, action, *, expected=None, prompt="", names=None):
        params = json.dumps(
            dict(action=action, expected=expected, prompt=prompt, names=names)
        )
        result = self.pipe.evaluate(
            f"({COMPOSER})({params})", by_value=action != "input"
        )
        if not result:
            raise RuntimeError(
                "No compatible ChatGPT composer is visible. Check the draft."
            )
        if isinstance(result, dict) and "error" in result:
            raise RuntimeError(result["error"])
        return result

    def status(self):
        self.pipe.window()
        return self._ui("status")

    def _navigate(self, destination, snapshot):
        expected, uri = route(destination, snapshot.get("destination"))
        before = self.status()
        target = self.pipe.target
        if before["account"] != snapshot["account"] or (
            not uri and before["destination"] != expected
        ):
            raise RuntimeError(
                "Your account or chat changed. Refresh the print dialog."
            )
        if uri:
            try:
                subprocess.run(
                    ["/usr/bin/chatgpt", uri],
                    stdin=-3,
                    stdout=-3,
                    stderr=-3,
                    timeout=10,
                    check=True,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise RuntimeError("Could not open the requested chat.") from exc
        self.pipe.call("Page.bringToFront", page=True)
        deadline = time.monotonic() + 12
        stable = 0
        while time.monotonic() < deadline:
            time.sleep(0.25)
            now = self.status()
            if self.pipe.target != target:
                raise RuntimeError(
                    "The ChatGPT window changed. Refresh the print dialog."
                )
            if (
                now["destination"] == expected
                and now["ready"]
                and now["account"] == snapshot["account"]
            ):
                stable += 1
                if stable >= 4:
                    return dict(destination=expected, account=now["account"])
            else:
                stable = 0
        raise RuntimeError(
            "Couldn't verify this chat. Expand the sidebar and check the conversation in ChatGPT."
        )

    def _upload(self, expected, files):
        entry = self._ui("prepare", expected=expected)
        if entry["local"]:
            # Local Work/Codex uses a native drop handler rather than a file input.
            data = {"items": [], "files": files, "dragOperationsMask": 1}
            for kind in ("dragEnter", "dragOver", "drop"):
                if kind == "drop":
                    self._ui("prepare", expected=expected)
                self.pipe.call(
                    "Input.dispatchDragEvent",
                    dict(type=kind, x=entry["x"], y=entry["y"], data=data),
                    page=True,
                )
        else:
            obj = self._ui("input", expected=expected)
            try:
                self.pipe.call(
                    "DOM.setFileInputFiles",
                    {"objectId": obj, "files": files},
                    page=True,
                )
            finally:
                self.pipe.call("Runtime.releaseObject", {"objectId": obj}, page=True)

    def deliver(self, destination, files, prompt, send, snapshot):
        expected = self._navigate(destination, snapshot)
        self._upload(expected, files)
        args = dict(expected=expected, names=[Path(path).name for path in files])
        stable = 0
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            time.sleep(0.25)
            if self._ui("verify", **args).get("verified"):
                stable += 1
                if stable >= 3:
                    break
            else:
                stable = 0
        else:
            raise RuntimeError(
                "Unable to verify all attachments. Review your draft in ChatGPT."
            )
        if prompt:
            if not self._ui("focus", **args).get("focused"):
                raise RuntimeError("Click the ChatGPT composer to finish this draft.")
            self.pipe.call("Input.insertText", {"text": prompt}, page=True)
            time.sleep(0.25)
        if not self._ui("verify", prompt=prompt, **args).get("verified"):
            raise RuntimeError("Draft changed. Review it in ChatGPT.")
        if not send:
            return "Attached to draft"
        # Never reissue this call, including after a timeout or disconnection.
        try:
            if not self._ui("submit", prompt=prompt, **args).get("clicked"):
                raise RuntimeError(UNCERTAIN)
            for _ in range(25):
                time.sleep(0.2)
                now = self.status()
                if (
                    expected["destination"] == "new"
                    and (now["destination"] or "").startswith("chat:")
                    and now["account"] == expected["account"]
                ):
                    return "Submitted"
                if self._ui("submitted", **args).get("cleared"):
                    return "Submitted"
        except (RuntimeError, OSError) as exc:
            raise RuntimeError(UNCERTAIN) from exc
        raise RuntimeError(UNCERTAIN)
