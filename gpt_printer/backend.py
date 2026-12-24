"""CUPS 2 backend. Deliver a filtered PDF to a desktop user, never to ChatGPT."""

from contextlib import nullcontext
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys

from . import jobs

URI = "gpt-printer:/"
SPOOL = Path("/var/spool/cups")
CANCEL = 5  # CUPS_BACKEND_CANCEL: do not retry the job or stop the queue.


def _owner(name: str) -> pwd.struct_passwd:
    # The CUPS owner is a routing hint, never authorization to send anything.
    # Only regular login accounts are supported. In particular, reject root,
    # system accounts, aliases, dynamic users and the anonymous nobody user.
    user = pwd.getpwnam(name)
    if (
        user.pw_name != name
        or not 1000 <= user.pw_uid <= 60000
        or user.pw_gid == 0
        or pwd.getpwuid(user.pw_uid).pw_name != name
    ):
        raise ValueError("Invalid print user")
    return user


def _input(job_id: int, filename: str):
    # A backend may receive a CUPS-owned spool filename instead of stdin.
    # Never open a client-supplied path as root.
    path = Path(filename)
    if path.parent != SPOOL or not re.fullmatch(
        rf"d{job_id:05d}-[0-9]{{3,}}", path.name
    ):
        raise ValueError("Invalid CUPS spool name")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError("Invalid CUPS spool file")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def _become(user: pwd.struct_passwd) -> None:
    # Never inspect /run/user, process the PDF or activate a session service
    # with scheduler credentials. Clear the real, effective AND saved IDs.
    os.chdir("/")
    os.umask(0o077)
    os.setgroups([])
    os.setresgid(user.pw_gid, user.pw_gid, user.pw_gid)
    os.setresuid(user.pw_uid, user.pw_uid, user.pw_uid)
    runtime = f"/run/user/{user.pw_uid}"
    os.environ.update(
        HOME=user.pw_dir,
        USER=user.pw_name,
        PATH="/usr/bin:/bin",
        XDG_RUNTIME_DIR=runtime,
        DBUS_SESSION_BUS_ADDRESS=f"unix:path={runtime}/bus",
    )


def main(args: list[str]) -> int:
    if not args:
        print(f'direct {URI} "GPT Printer" "ChatGPT"')
        return 0
    if (
        os.geteuid() != 0
        or os.environ.get("DEVICE_URI") != URI
        or len(args) not in (5, 6)
        or not re.fullmatch(r"[1-9][0-9]{0,9}", args[0])
    ):
        print("ERROR: Invalid GPT Printer backend invocation.", file=sys.stderr)
        return CANCEL
    os.environ.clear()
    try:
        job_id = int(args[0])
        owner = _owner(args[1])
        stream = (
            _input(job_id, args[5]) if len(args) == 6 else nullcontext(sys.stdin.buffer)
        )
        with stream as source:
            _become(owner)
            jobs.stage_stream(source, args[2])
    except (KeyError, ValueError, OSError, RuntimeError):
        print("ERROR: Cannot stage PDF for a local desktop session.", file=sys.stderr)
        return CANCEL

    try:
        # A distinct instance avoids losing jobs during chooser shutdown.
        # The session unit inherits its own display and holds the queue lock.
        subprocess.run(
            [
                "/usr/bin/systemctl",
                "--user",
                "--no-ask-password",
                "start",
                f"gpt-printer-queue@{job_id}.service",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        print(
            "ERROR: Could not open print dialog. Review with gpt-printer queue.",
            file=sys.stderr,
        )
        return CANCEL
    return 0
