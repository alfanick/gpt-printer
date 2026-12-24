"""One launcher owns the CDP pipe. Other processes may request staged jobs only."""

from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import socket
import stat
import struct
import sys
from typing import Any

from .desktop import Desktop, UNCERTAIN
from .jobs import spool
from .menu import BINARY
from .pipe import Pipe
from .threads import threads as threads

LIMIT = 256 * 1024
OFFLINE = "Open ChatGPT from the applications menu and refresh. If it was already running at installation, quit and reopen it once."
_snapshot: dict[str, Any] = {}


def _socket_path() -> Path:
    return (
        Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
        / "gpt-printer"
        / "desktop.sock"
    )


def _read(conn: socket.socket) -> dict:
    raw = bytearray()
    while len(raw) <= LIMIT:
        part = conn.recv(16384)
        if not part:
            break
        raw.extend(part)
        if raw.endswith(b"\n"):
            break
    if not raw or len(raw) > LIMIT:
        raise RuntimeError("Unexpected message size from gpt-printer.")
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise RuntimeError("Invalid gpt-printer message.")
    return result


def _write(conn: socket.socket, msg: dict):
    payload = json.dumps(msg, ensure_ascii=False).encode() + b"\n"
    if len(payload) > LIMIT:
        raise RuntimeError(
            "The request is too large. Try fewer pages or shorter instructions."
        )
    conn.sendall(payload)


def _same_user(conn: socket.socket) -> bool:
    credentials = conn.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
    )
    return struct.unpack("3i", credentials)[1] == os.getuid()


def _request(op: str, **kwargs):
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(150 if op == "deliver" else 8)
        try:
            conn.connect(str(_socket_path()))
            if not _same_user(conn):
                raise RuntimeError("Unexpected launcher user.")
            _write(conn, dict(op=op, **kwargs))
        except OSError:
            raise RuntimeError(OFFLINE) from None
        try:
            response = _read(conn)
        except (OSError, ValueError, RuntimeError):
            raise RuntimeError(UNCERTAIN if op == "deliver" else OFFLINE) from None
        if "error" in response:
            raise RuntimeError(response["error"])
        return response["result"]


def status() -> dict:
    global _snapshot
    _snapshot = _request("status")
    return dict(
        ready=_snapshot.get("ready", False),
        dot=_snapshot.get("dot"),
        current=(_snapshot.get("destination") or "").startswith("chat:"),
    )


def deliver(destination: str, files: list[Path], prompt: str, send: bool) -> str:
    if not _snapshot.get("ready"):
        raise RuntimeError(OFFLINE)
    return _request(
        "deliver",
        destination=destination,
        files=[str(f) for f in files],
        prompt=prompt,
        send=send,
        snapshot=_snapshot,
    )


def _validate_files(files: list[str]) -> None:
    root = spool()
    if not files or len(set(files)) != len(files):
        raise RuntimeError("Choose files from one print job.")
    job = None
    for name in files:
        path = Path(name)
        if (
            path.resolve(strict=True) != path
            or not path.is_relative_to(root)
            or not path.is_file()
        ):
            raise RuntimeError("Files must come from the print queue.")
        parts = path.relative_to(root).parts
        if not (
            (len(parts) == 2 and path.suffix == ".pdf")
            or (len(parts) == 3 and parts[1] == "pages" and path.suffix == ".png")
        ):
            raise RuntimeError("Unexpected attachment format.")
        if job and parts[0] != job:
            raise RuntimeError("Select one print job.")
        job = parts[0]
        if not (root / job / ".pending").is_file():
            raise RuntimeError("This print job has already been handled.")


def _serve_one(conn: socket.socket, desktop: Desktop) -> None:
    if not _same_user(conn):
        return
    conn.settimeout(4)
    try:
        msg = _read(conn)
        if msg["op"] == "status":
            result = desktop.status()
        elif msg["op"] == "deliver" and type(msg.get("send")) is bool:
            _validate_files(msg["files"])
            result = desktop.deliver(
                msg["destination"],
                msg["files"],
                msg["prompt"],
                msg["send"],
                msg["snapshot"],
            )
        else:
            raise RuntimeError("Unsupported command.")
        response = {"result": result}
    except RuntimeError as exc:
        response = {"error": str(exc)}
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        response = {
            "error": "Desktop communication failed. Check ChatGPT before retrying."
        }
    _write(conn, response)


def _fallback_check() -> str:
    # A desktop may expose just a window frame. Never synthesize unverified
    # keystrokes if the active account, target and files cannot be identified.
    try:
        import gi

        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi

        Atspi.set_timeout(500, 1000)
        root = Atspi.get_desktop(0)
        for i in range(root.get_child_count()):
            node = root.get_child_at_index(i)
            if not node or node.get_name().lower() not in ("codex", "chatgpt"):
                continue
            for j in range(node.get_child_count()):
                frame = node.get_child_at_index(j)
                if frame and frame.get_child_count() and frame.get_child_at_index(0):
                    return "Accessibility is available but cannot verify the active conversation securely."
    except (ImportError, ValueError, RuntimeError, AttributeError):
        pass
    return "Linux accessibility did not expose a usable composer."


def start_chatgpt(urls: list[str]) -> int:
    if any(url.startswith("-") for url in urls):
        raise RuntimeError(
            "Only links and filenames can be opened via the desktop entry."
        )
    command = [str(BINARY), *urls]
    with ExitStack() as stack:
        try:
            spool()
            path = _socket_path()
            lock = stack.enter_context(path.with_suffix(".lock").open("a"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if path.exists():
                if not stat.S_ISSOCK(path.lstat().st_mode):
                    raise RuntimeError("Unexpected file in the desktop directory.")
                path.unlink()
            listener = stack.enter_context(socket.socket(socket.AF_UNIX))
            listener.bind(str(path))
            stack.callback(path.unlink, missing_ok=True)
            path.chmod(0o600)
            listener.listen(5)
            listener.settimeout(0.5)
            pipe = Pipe(command)
        except (RuntimeError, OSError):
            # A second activation goes to the vendor binary. If local setup
            # fails before spawn, still launch ChatGPT without printing support.
            stack.close()
            os.execv(command[0], command)
        try:
            try:
                pipe.call("Browser.getVersion", timeout=30)
            except (OSError, RuntimeError):
                raise RuntimeError(OFFLINE + " " + _fallback_check()) from None
            desktop = Desktop(pipe)
            while not pipe.exited():
                try:
                    conn, _ = listener.accept()
                except TimeoutError:
                    continue
                with conn:
                    try:
                        _serve_one(conn, desktop)
                    except OSError:
                        # The chooser may have closed during an upload.
                        continue
        except KeyboardInterrupt:
            print("Launcher stopped.", file=sys.stderr)
        finally:
            pipe.close()
    return 0
