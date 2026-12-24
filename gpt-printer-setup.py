#!/usr/bin/python3
"""Standalone release installer and the installed setup/doctor/uninstall commands."""

import argparse
import json
import os
import platform
import pwd
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import ExitStack
from pathlib import Path

BASE = "https://alfanick.github.io/gpt-printer"
DOWNLOAD = "https://github.com/alfanick/gpt-printer/releases/latest/download/gpt-printer-setup.py"
CHATGPT_DOC = "https://learn.chatgpt.com/docs/linux/linux-app"
FINGERPRINT = "@GPG_FINGERPRINT@"  # Pinned when publishing the release asset
CLI = Path("/usr/bin/gpt-printer")
QUEUE = "ChatGPT"
PORT = 8631
URI = f"ipp://127.0.0.1:{PORT}/ipp/print"
UNIT = "gpt-printer.service"
OWNER = f"GPT Printer local uid {os.getuid()}"
SYSTEM_PATH = "/usr/bin:/usr/sbin:/bin:/sbin"
COMMON = "cups cups-filters"
PACKAGES = {
    "apt": f"{COMMON} cups-client cups-ipp-utils python3 python3-gi python3-cairo python3-gi-cairo "
    "gir1.2-gdkpixbuf-2.0 gir1.2-gtk-4.0 gir1.2-atspi-2.0 poppler-utils",
    "dnf": f"{COMMON} cups-client cups-printerapp cups-ipptool python3 python3-gobject "
    "python3-cairo gdk-pixbuf2 gobject-introspection gtk4 at-spi2-core poppler-utils",
    "pacman": f"{COMMON} python python-gobject python-cairo gdk-pixbuf2 gtk4 at-spi2-core poppler",
}
REPOS = {
    "apt": (
        Path("/etc/apt/keyrings/gpt-printer.asc"),
        Path("/etc/apt/sources.list.d/gpt-printer.sources"),
        f"Types: deb\nURIs: {BASE}/apt/\nSuites: ./\nSigned-By: /etc/apt/keyrings/gpt-printer.asc\n",
    ),
    "dnf": (
        Path("/etc/pki/rpm-gpg/RPM-GPG-KEY-gpt-printer"),
        Path("/etc/yum.repos.d/gpt-printer.repo"),
        f"[gpt-printer]\nname=GPT Printer\nbaseurl={BASE}/rpm/\nenabled=1\ngpgcheck=1\n"
        "repo_gpgcheck=1\ngpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-gpt-printer\n",
    ),
}


class SetupError(Exception):
    pass


def run(*args, timeout=10):
    """Capture only diagnostics we explicitly need, always targeting local CUPS."""
    return subprocess.run(
        [str(a) for a in args],
        capture_output=True,
        text=True,
        timeout=timeout,
        errors="replace",
        stdin=subprocess.DEVNULL,
        env=dict(os.environ, LC_ALL="C", PATH=SYSTEM_PATH, CUPS_SERVER="localhost"),
    )


def execute(*args):
    # Leave stdin and output attached for sudo, GPG prompts and package transaction review.
    subprocess.run(
        [str(a) for a in args], check=True, env=dict(os.environ, PATH=SYSTEM_PATH)
    )


def confirm(message):
    try:
        return input(message + " [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def manager(release):
    distro = release.get("ID")
    version = release.get("VERSION_ID", "")
    if (
        distro == "ubuntu"
        and version in ("24.04", "26.04")
        or distro == "debian"
        and version == "13"
        or distro == "linuxmint"
        and version.split(".")[0] in ("22", "27")
    ):
        return "apt"
    if distro == "fedora" and version in ("43", "44"):
        return "dnf"
    if distro == "arch":
        return "pacman"
    return None


def present(pm, name):
    if pm == "apt":
        result = run("dpkg-query", "-W", "-f=${db:Status-Status}", name)
        return result.returncode == 0 and result.stdout.strip() == "installed"
    return (
        run(
            "rpm" if pm == "dnf" else "pacman", "-q" if pm == "dnf" else "-Q", name
        ).returncode
        == 0
    )


def available(pm, name):
    # Inspect the local index without refreshing repositories during preflight.
    if pm == "apt":
        result = run("apt-cache", "policy", name)
        return bool(re.search(r"Candidate:\s+(?!\(none\))\S+", result.stdout))
    if pm == "dnf":
        return run("dnf", "--cacheonly", "list", "--available", name).returncode == 0
    return run("pacman", "-Si", name).returncode == 0


def executable(name):
    return shutil.which(name, path=SYSTEM_PATH)


def user_active():
    return run("systemctl", "--user", "is-active", "--quiet", UNIT).returncode == 0


def scheduler_active():
    return run("systemctl", "is-active", "--quiet", "cups.service").returncode == 0


def local_server():
    return (
        "/run/cups/cups.sock"
        if Path("/run/cups/cups.sock").is_socket()
        else "localhost"
    )


def port_free():
    # ippeveprinter binds both address families even with DNS-SD disabled.
    for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as sock:
                sock.bind((host, PORT))
        except OSError:
            return False
    return True


def queue_state():
    result = run("lpstat", "-h", local_server(), "-v")
    if (
        result.returncode
        and "No destinations added" not in result.stderr + result.stdout
    ):
        raise SetupError(
            "Cannot inspect local CUPS queues. Check lpstat -h localhost -v."
        )
    for line in result.stdout.splitlines():
        prefix, _, uri = line.partition(": ")
        if prefix.casefold() == f"device for {QUEUE}".casefold():
            info = run("lpstat", "-h", local_server(), "-l", "-p", QUEUE)
            owned = any(
                item.strip() == f"Location: {OWNER}"
                for item in info.stdout.splitlines()
            )
            return "owned" if uri.strip() == URI and owned else "conflict"
        if uri.strip() == URI and "/" not in prefix:
            return "conflict"
    return "absent"


def ipp_ready():
    result = run(
        "ipptool", "-tv", "-T", "2", URI, "get-printer-attributes.test", timeout=5
    )
    return result.returncode == 0 and any(
        "document-format-supported" in line and "application/pdf" in line
        for line in result.stdout.splitlines()
    )


def automation_ready():
    return CLI.is_file() and run(CLI, "probe", timeout=30).returncode == 0


def files():
    systemd = (
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        / "systemd/user"
    )
    hook = Path.home() / ".local/libexec/gpt-printer-intake"
    service = f"""# Managed by GPT Printer
[Unit]
Description=GPT Printer local PDF receiver

[Service]
Type=simple
UMask=0077
RuntimeDirectory=gpt-printer-ipp
RuntimeDirectoryMode=0700
ExecStart={executable("ippeveprinter") or "ippeveprinter"} -n localhost -r off -p {PORT} -f application/pdf -s 10,10 -d %t/gpt-printer-ipp -K %t/gpt-printer-ipp -c %h/.local/libexec/gpt-printer-intake --no-web-forms {QUEUE}
StandardOutput=null
StandardError=null
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
"""
    return {
        hook: (f'#!/bin/sh\nexec {CLI} intake "$1"\n', 0o700),
        systemd / UNIT: (service, 0o600),
    }


def managed(path, expected):
    if (
        path.is_symlink()
        or path.exists()
        and (not path.is_file() or path.read_bytes() != expected)
    ):
        raise SetupError(f"Refusing to replace or delete an unrelated file at {path}.")
    return path.exists()


def private_runtime():
    root = Path(os.getenv("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    if not root.is_absolute():
        return False
    try:
        for path in (root, root / "gpt-printer", root / "gpt-printer/jobs"):
            if path != root and not path.exists() and not path.is_symlink():
                continue
            meta = path.lstat()
            if (
                not stat.S_ISDIR(meta.st_mode)
                or meta.st_uid != os.getuid()
                or meta.st_mode & 0o077
                or not os.access(path, os.W_OK | os.X_OK)
            ):
                return False
    except OSError:
        return False
    return len(os.fsencode(root / "gpt-printer/desktop.sock")) < 108


def preflight():
    release = platform.freedesktop_os_release()
    pm = manager(release)
    arch = platform.machine()
    checks = {}

    def record(key, status, detail):
        checks[key] = {"status": status, "detail": detail}

    record(
        "platform",
        "ok" if pm and arch in {"x86_64", "aarch64", "arm64"} else "blocked",
        f"{release.get('PRETTY_NAME', 'Unknown')} ({arch})",
    )
    record(
        "python",
        "ok" if sys.version_info >= (3, 11) else "blocked",
        f"{platform.python_version()} (requires Python 3.11 or later)",
    )
    safe_runtime = private_runtime()
    record(
        "runtime_directory",
        "ok" if safe_runtime else "blocked",
        "Private login directory available"
        if safe_runtime
        else "Check XDG_RUNTIME_DIR ownership, permissions and socket path length",
    )
    graphical = os.getuid() != 0 and (
        os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")
    )
    bus = (
        executable("systemctl")
        and run("systemctl", "--user", "is-system-running").stdout.strip()
    )
    session = graphical and bus in {"running", "degraded", "starting"}
    record(
        "session",
        "ok" if session else "blocked",
        "Desktop and user systemd available"
        if session
        else "Run as the logged-in desktop user",
    )
    record(
        "admin",
        "ok" if executable("sudo") else "blocked",
        "sudo authorization checked on confirmation"
        if executable("sudo")
        else "Install sudo first",
    )
    if not pm or not executable(pm):
        record(
            "packages", "blocked", "Unsupported or unavailable system package manager"
        )
        return pm, [], checks

    chat = present(pm, "chatgpt-bin" if pm == "pacman" else "chatgpt") and executable(
        "chatgpt"
    )
    record(
        "chatgpt",
        "ok" if chat else "blocked",
        chat or f"Install ChatGPT first at {CHATGPT_DOC}",
    )
    missing = [
        name for name in PACKAGES[pm].split() + ["gpt-printer"] if not present(pm, name)
    ]
    unresolved = [p for p in missing if p != "gpt-printer" and not available(pm, p)]
    record(
        "packages",
        "pending" if missing else "ok",
        "Missing " + ", ".join(missing)
        if missing
        else "All runtime packages installed",
    )
    if unresolved:
        record(
            "index",
            "pending",
            "Not in local cache, verify before installing: " + ", ".join(unresolved),
        )
    if "gpt-printer" in missing:
        ready = (
            pm in REPOS
            and executable("gpg")
            and re.fullmatch(r"(?:[A-F0-9]{40}|[A-F0-9]{64})", FINGERPRINT)
        )
        hint = (
            "Install the project PKGBUILD first"
            if pm == "pacman"
            else f"Need GnuPG and the release installer from {DOWNLOAD}"
        )
        record("repository", "pending" if ready else "blocked", BASE if ready else hint)
    if not set(missing).difference({"gpt-printer"}):
        tools = [
            "lpadmin",
            "lpstat",
            "ippeveprinter",
            "ipptool",
            "pdftocairo",
            "pdfinfo",
        ]
        bad = [name for name in tools if not executable(name)]
        imports = run(
            "/usr/bin/python3",
            "-I",
            "-c",
            'import gi, cairo; gi.require_foreign("cairo"); gi.require_version("Gtk","4.0"); '
            'gi.require_version("GdkPixbuf","2.0"); gi.require_version("Atspi","2.0"); '
            'gi.require_version("Gdk","4.0"); '
            "from gi.repository import Gtk, Atspi, GdkPixbuf, Gdk, Gio, GLib, Pango",
        )
        if imports.returncode:
            bad.append("Python GI (GTK 4, GdkPixbuf, Cairo and AT-SPI)")
        record(
            "runtime",
            "blocked" if bad else "ok",
            ", ".join(bad) if bad else "Print tools, GTK, GdkPixbuf, Cairo and AT-SPI",
        )
    active = scheduler_active() if executable("systemctl") else False
    record(
        "cups",
        "ok" if active else "pending",
        "Active" if active else "Local CUPS needs activation",
    )
    state = queue_state() if active and executable("lpstat") else "unknown"
    record(
        "queue",
        {"owned": "ok", "conflict": "blocked"}.get(state, "pending"),
        f"{QUEUE} {state}",
    )
    for path, (content, _) in files().items():
        managed(path, content.encode())
    running = session and user_active()
    if running and not all(p.exists() for p in files()):
        record("listener", "blocked", "A different user unit already uses " + UNIT)
    elif running:
        ready = ipp_ready() if executable("ipptool") else False
        enabled = (
            run("systemctl", "--user", "is-enabled", "--quiet", UNIT).returncode == 0
        )
        if ready and not enabled:
            record(
                "listener",
                "pending",
                "PDF IPP endpoint needs to be enabled for future sessions",
            )
        else:
            record(
                "listener",
                "ok" if ready else "blocked",
                "PDF IPP endpoint" if ready else "IPP probe failed",
            )
    else:
        free = port_free()
        record(
            "listener",
            "pending" if free else "blocked",
            f"Loopback port {PORT} available"
            if free
            else f"Port {PORT} busy or IPv6 loopback unavailable",
        )
    automation = chat and session and not missing and automation_ready()
    record(
        "automation",
        "ok" if automation else "pending",
        "Desktop integration ready"
        if automation
        else "Start ChatGPT with gpt-printer launch, then rerun setup",
    )
    return pm, missing, checks


def verify_key(key, fingerprint):
    if not re.fullmatch(r"(?:[A-F0-9]{40}|[A-F0-9]{64})", fingerprint):
        raise SetupError(f"This copy has no signing key pin. Download {DOWNLOAD}.")
    result = run(
        "gpg",
        "--no-options",
        "--homedir",
        key.parent,
        "--batch",
        "--with-colons",
        "--show-keys",
        key,
    )
    primary = []
    previous = None
    for line in result.stdout.splitlines():
        fields = line.split(":")
        if fields[0] == "pub":
            primary.append(None)
        if fields[0] == "fpr" and previous == "pub" and len(fields) > 9:
            primary[-1] = fields[9]
        previous = fields[0]
    if result.returncode or primary != [fingerprint]:
        raise SetupError(
            "Repository signing key differs from the release fingerprint. Stopping."
        )


def install_packages(pm, missing):
    with tempfile.TemporaryDirectory() as folder, ExitStack() as rollback:
        if "gpt-printer" in missing:
            if pm not in REPOS:
                raise SetupError(
                    "Install gpt-printer with the Arch PKGBUILD before running setup."
                )
            key_path, repo_path, content = REPOS[pm]
            key = Path(folder) / "signing-key.asc"
            with urllib.request.urlopen(
                BASE + "/signing-key.asc", timeout=20
            ) as response:
                if not response.geturl().startswith("https://"):
                    raise SetupError("The signing key must be downloaded over HTTPS.")
                key.write_bytes(response.read(1024 * 1024))
            verify_key(key, FINGERPRINT)
            repo = Path(folder) / repo_path.name
            repo.write_text(content)
            additions = [
                (src, dst)
                for src, dst in ((key, key_path), (repo, repo_path))
                if not managed(dst, src.read_bytes())
            ]
            for src, dst in additions:
                execute("sudo", "install", "-D", "-m", "0644", src, dst)
                rollback.callback(execute, "sudo", "rm", "--", dst)

        if pm == "apt":
            execute("sudo", "apt-get", "-o", "APT::Update::Error-Mode=any", "update")
            unavailable = [p for p in missing if not available(pm, p)]
            if unavailable:
                raise SetupError("No APT candidate for " + ", ".join(unavailable))
            execute("sudo", "apt-get", "--no-remove", "install", *missing)
        elif pm == "dnf":
            execute("sudo", "dnf", "--refresh", "install", *missing)
        else:
            execute("sudo", "pacman", "-S", "--needed", *missing)
        rollback.pop_all()


def check_report(checks, as_json=False):
    ready = all(check["status"] == "ok" for check in checks.values())
    if as_json:
        print(json.dumps({"ready": ready, "checks": checks}))
    else:
        for name, check in checks.items():
            print(f"[{check['status']}] {name}  {check['detail']}")
    return ready


def admin_queue(*args):
    execute("sudo", "lpadmin", "-h", local_server(), *args)


def remove_queue():
    if queue_state() == "owned":
        admin_queue("-x", QUEUE)


def user_systemctl(*args):
    execute("systemctl", "--user", *args)


def activate():
    """Only register the CUPS destination once the two live probes succeed."""
    with ExitStack() as rollback:
        if not scheduler_active():
            # Start CUPS for this boot and enable only socket activation for later logins.
            if run("systemctl", "is-enabled", "--quiet", "cups.socket").returncode:
                execute("sudo", "systemctl", "enable", "cups.socket")
                rollback.callback(
                    execute, "sudo", "systemctl", "disable", "cups.socket"
                )
            socket_inactive = run(
                "systemctl", "is-active", "--quiet", "cups.socket"
            ).returncode
            if socket_inactive:
                rollback.callback(execute, "sudo", "systemctl", "stop", "cups.socket")
            execute("sudo", "systemctl", "start", "cups.service")
            rollback.callback(execute, "sudo", "systemctl", "stop", "cups.service")
        state = queue_state()
        if state == "conflict":
            raise SetupError(
                "Another print queue uses the name ChatGPT or the reserved destination."
            )

        rollback.callback(user_systemctl, "daemon-reload")
        for path, (content, mode) in files().items():
            if managed(path, content.encode()):
                continue
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with path.open("x") as new:
                rollback.callback(path.unlink, missing_ok=True)
                os.fchmod(new.fileno(), mode)
                new.write(content)
        user_systemctl("daemon-reload")
        if run("systemctl", "--user", "is-enabled", "--quiet", UNIT).returncode:
            user_systemctl("enable", UNIT)
            rollback.callback(user_systemctl, "disable", UNIT)
        if not user_active():
            rollback.callback(user_systemctl, "stop", UNIT)
            user_systemctl("start", UNIT)

        for _ in range(10):
            if user_active() and ipp_ready():
                break
            time.sleep(0.25)
        else:
            raise SetupError(
                "Local IPP PDF probe failed. Check port 8631, IPv6 loopback and Avahi."
            )
        if not automation_ready():
            raise SetupError(
                "ChatGPT integration is unavailable. Run gpt-printer launch, then repeat setup."
            )
        if state == "absent":
            # Recheck after the probes in case a concurrent installation won the race.
            if queue_state() != "absent":
                raise SetupError("Printer changed during setup. Re-run doctor.")
            rollback.callback(remove_queue)
            user = pwd.getpwuid(os.getuid()).pw_name
            admin_queue(
                "-p",
                QUEUE,
                "-E",
                "-v",
                URI,
                "-m",
                "everywhere",
                "-D",
                QUEUE,
                "-L",
                OWNER,
                "-o",
                "printer-is-shared=false",
                "-u",
                f"allow:{user}",
            )
            if queue_state() != "owned":
                raise SetupError("Could not verify the registered local print queue.")
        rollback.pop_all()
    print("ChatGPT is ready in the print dialog.")


def uninstall():
    if os.getuid() == 0:
        raise SetupError("Run uninstall as the desktop user who ran setup.")
    paths = [p for p, (data, _) in files().items() if managed(p, data.encode())]
    if not scheduler_active() and paths:
        raise SetupError(
            "Local CUPS is inactive. Start cups.service first to check the queue."
        )
    owned = scheduler_active() and queue_state() == "owned"
    if not paths and not owned:
        print("No managed GPT Printer installation found for this account.")
        return
    if not confirm(
        "Remove this account's managed printer and receiver? Packages and CUPS stay installed."
    ):
        return
    if owned:
        execute("sudo", "-v")
        remove_queue()
    if any(p.name == UNIT for p in paths):
        user_systemctl("disable", "--now", UNIT)
    for path in paths:
        path.unlink()
    user_systemctl("daemon-reload")
    print(
        "GPT Printer setup removed. See docs/install.md for optional package and repository removal."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=("setup", "doctor", "uninstall"), nargs="?", default="setup"
    )
    parser.add_argument(
        "--json", action="store_true", help="Machine-readable doctor output"
    )
    args = parser.parse_args()
    if args.json and args.command != "doctor":
        parser.error("--json is only valid with doctor")
    try:
        if args.command == "uninstall":
            uninstall()
            return 0
        pm, missing, checks = preflight()
        ready = check_report(checks, args.json)
        if args.command == "doctor":
            return 0 if ready else 1
        if ready:
            print("GPT Printer is already configured.")
            return 0
        if any(c["status"] == "blocked" for c in checks.values()):
            raise SetupError("Resolve the blocked checks before running setup again.")
        if missing:
            if "gpt-printer" in missing:
                print(
                    f"Configure the signed {pm} repository at {BASE} with fingerprint {FINGERPRINT}."
                )
            if not confirm(
                "Refresh package metadata and install the listed missing packages?"
            ):
                return 1
            execute("sudo", "-v")
            install_packages(pm, missing)
            # Check again in the installed copy, including new runtime dependencies.
            return subprocess.call([str(CLI), "setup"])
        if checks["automation"]["status"] != "ok":
            raise SetupError(
                "Quit ChatGPT yourself, open GPT Printer or run gpt-printer launch, "
                "then run gpt-printer setup from another terminal."
            )
        if not confirm(
            "Enable local CUPS if necessary, enable the per-user receiver and add the ChatGPT queue?"
        ):
            return 1
        execute("sudo", "-v")
        activate()
        return 0
    except (
        SetupError,
        OSError,
        subprocess.SubprocessError,
        KeyboardInterrupt,
    ) as error:
        message = str(error) or "Setup interrupted"
        if args.json:
            print(json.dumps({"ready": False, "error": message}))
        else:
            print(f"gpt-printer: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
