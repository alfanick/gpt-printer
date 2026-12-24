"""Retire the 0.1 receiver only from the account that installed it."""

import os
from pathlib import Path
import stat
import subprocess

UNIT = "gpt-printer.service"
HOOK = b'#!/bin/sh\nexec /usr/bin/gpt-printer intake "$1"\n'
# Match the exact output of 0.1's files(), even if ippeveprinter is now gone.
SERVICES = {
    f"""# Managed by GPT Printer
[Unit]
Description=GPT Printer local PDF receiver

[Service]
Type=simple
UMask=0077
RuntimeDirectory=gpt-printer-ipp
RuntimeDirectoryMode=0700
ExecStart={prefix}ippeveprinter -n localhost -r off -p 8631 -f application/pdf -s 10,10 -d %t/gpt-printer-ipp -K %t/gpt-printer-ipp -c %h/.local/libexec/gpt-printer-intake --no-web-forms ChatGPT
StandardOutput=null
StandardError=null
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
""".encode()
    for prefix in ("/usr/bin/", "/usr/sbin/", "/bin/", "/sbin/", "")
}


def _managed(path: Path, templates: set[bytes]) -> bool:
    info = path.lstat()
    return (
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and info.st_nlink == 1
        and any(len(data) == info.st_size for data in templates)
        and path.read_bytes() in templates
    )


def _systemctl(*args: str) -> bytes:
    return subprocess.run(
        ["/usr/bin/systemctl", "--user", "--no-ask-password", *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=3,
        check=True,
    ).stdout


def migrate() -> None:
    """Best effort. Leave the old unit for a later login if systemd is offline."""
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        return
    try:
        home = Path.home()
        config = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config")
        service = config / "systemd/user" / UNIT
        hook = home / ".local/libexec/gpt-printer-intake"
        if (
            not home.is_absolute()
            or not config.is_absolute()
            or not _managed(service, SERVICES)
        ):
            return
        # Another unit or a drop-in could take precedence over the file on disk.
        state = _systemctl(
            "show",
            "--all",
            "--property=LoadState,FragmentPath,DropInPaths,NeedDaemonReload",
            UNIT,
        )
        if set(state.splitlines()) != {
            b"LoadState=loaded",
            b"FragmentPath=" + os.fsencode(service),
            b"DropInPaths=",
            b"NeedDaemonReload=no",
        } or not _managed(service, SERVICES):
            return
        _systemctl("disable", "--now", UNIT)
        if not _managed(service, SERVICES):
            return
        if hook.exists() and _managed(hook, {HOOK}):
            hook.unlink()
        service.unlink()
        _systemctl("daemon-reload")
    except (OSError, RuntimeError, subprocess.SubprocessError):
        # An upgrade must never prevent ChatGPT or the print chooser from opening.
        return
