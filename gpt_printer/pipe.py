"""A private, inherited Chromium pipe. No debugging server or TCP listener."""

import json
import os
import select
import time
from typing import Any


class Pipe:
    def __init__(self, command: list[str]):
        child_in, self.writer = os.pipe()
        self.reader, child_out = os.pipe()
        self.counter = 0
        self.buffer = bytearray()
        self.session = ""
        self.target = ""
        try:
            # posix_spawn performs the two descriptor mappings in the child.
            # os.pipe gives us non-inheritable descriptors, in ascending order.
            self.pid = os.posix_spawnp(
                command[0],
                [*command, "--remote-debugging-pipe"],
                os.environ,
                file_actions=[
                    (os.POSIX_SPAWN_DUP2, child_in, 3),
                    (os.POSIX_SPAWN_DUP2, child_out, 4),
                    (os.POSIX_SPAWN_OPEN, 1, os.devnull, os.O_WRONLY, 0),
                    (os.POSIX_SPAWN_OPEN, 2, os.devnull, os.O_WRONLY, 0),
                ],
            )
        except OSError:
            self.close()
            raise
        finally:
            os.close(child_in)
            os.close(child_out)

    def close(self) -> None:
        os.close(self.writer)
        os.close(self.reader)

    def exited(self) -> bool:
        return bool(os.waitpid(self.pid, os.WNOHANG)[0])

    def call(
        self,
        method: str,
        params: dict | None = None,
        *,
        page: bool = False,
        timeout: float = 10,
    ) -> dict:
        self.counter += 1
        message: dict[str, Any] = {
            "method": method,
            "id": self.counter,
            "params": params or {},
        }
        if page:
            message["sessionId"] = self.session
        deadline = time.monotonic() + timeout
        data = memoryview(json.dumps(message).encode() + b"\0")
        while data:
            if not select.select(
                [], [self.writer], [], max(0, deadline - time.monotonic())
            )[1]:
                raise RuntimeError("ChatGPT stopped reading the private pipe.")
            data = data[os.write(self.writer, data[:4096]) :]
        while time.monotonic() < deadline:
            end = self.buffer.find(0)
            if end < 0:
                if not select.select(
                    [self.reader], [], [], max(0, deadline - time.monotonic())
                )[0]:
                    break
                chunk = os.read(self.reader, 65536)
                if not chunk:
                    raise RuntimeError(
                        "Quit ChatGPT, then reopen it from the applications menu."
                    )
                self.buffer.extend(chunk)
                if len(self.buffer) > 8_000_000:
                    raise RuntimeError("Unexpected response size from ChatGPT.")
                continue
            reply = json.loads(self.buffer[:end])
            del self.buffer[: end + 1]
            if reply.get("id") != self.counter:
                continue
            if "error" in reply:
                self.target = self.session = ""
                raise RuntimeError(
                    f"ChatGPT could not perform {method}. Check the desktop window."
                )
            return reply["result"]
        raise RuntimeError("ChatGPT did not respond. Check the desktop window.")

    def window(self) -> None:
        pages = [
            t["targetId"]
            for t in self.call("Target.getTargets")["targetInfos"]
            if t["type"] == "page"
            and t["url"].split("?")[0].split("#")[0] == "app://-/index.html"
        ]
        if len(pages) != 1:
            raise RuntimeError("Open a single main ChatGPT window before printing.")
        if self.target != pages[0]:
            self.session = self.call(
                "Target.attachToTarget", {"targetId": pages[0], "flatten": True}
            )["sessionId"]
            self.target = pages[0]

    def evaluate(self, expression: str, *, by_value: bool = True) -> Any:
        answer = self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": by_value},
            page=True,
        )
        if "exceptionDetails" in answer:
            raise RuntimeError(
                "The ChatGPT composer has changed. Check desktop compatibility."
            )
        value = answer["result"]
        return value.get("value" if by_value else "objectId")
