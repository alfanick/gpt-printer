#!/usr/bin/python3
"""Standalone release installer and read-only diagnostics for GPT Printer."""

import argparse
import json
import os
import platform
import re
import shutil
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
URI = "gpt-printer:/"
OWNER = "GPT Printer local PDF backend"
LEGACY_URI = "ipp://127.0.0.1:8631/ipp/print"
PPD = "/usr/share/gpt-printer/ChatGPT.ppd"
OVERLAY = Path("/usr/local/share/applications/chatgpt.desktop")
MAINTAIN = Path("/usr/share/gpt-printer/maintain")
SYSTEM_PATH = "/usr/bin:/usr/sbin:/bin:/sbin"
COMMON = "cups cups-filters"
PACKAGES = {
    "apt": f"{COMMON} cups-client python3 python3-gi python3-cairo python3-gi-cairo "
    "gir1.2-gdkpixbuf-2.0 gir1.2-gtk-4.0 gir1.2-atspi-2.0 poppler-utils",
    "dnf": f"{COMMON} cups-client python3 python3-gobject "
    "python3-cairo gdk-pixbuf2 gobject-introspection gtk4 at-spi2-core libglvnd-gles poppler-utils",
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


def scheduler_active():
    return run("systemctl", "is-active", "--quiet", "cups.service").returncode == 0


def local_server():
    return (
        "/run/cups/cups.sock"
        if Path("/run/cups/cups.sock").is_socket()
        else "localhost"
    )


def queue_state():
    result = run("lpstat", "-h", local_server(), "-v")
    if (
        result.returncode
        and "No destinations added" not in result.stderr + result.stdout
    ):
        raise SetupError("Cannot inspect local CUPS queues.")
    for line in result.stdout.splitlines():
        prefix, _, uri = line.partition(": ")
        if prefix.casefold() == f"device for {QUEUE}".casefold():
            info = run("lpstat", "-h", local_server(), "-l", "-p", QUEUE)
            if info.returncode:
                raise SetupError("Cannot inspect the ChatGPT printer.")
            for item in info.stdout.splitlines():
                location = item.strip()
                if uri.strip() == URI and location == f"Location: {OWNER}":
                    return "owned"
                if uri.strip() == LEGACY_URI and re.fullmatch(
                    r"Location: GPT Printer local uid [0-9]+", location
                ):
                    return "legacy"
            return "conflict"
    return "absent"


def configure_queue(*, remove=False):
    # Let systemd finish opening the local scheduler. Never target a remote server.
    for retry in range(20):
        try:
            state = queue_state()
            break
        except SetupError:
            if remove:
                print(
                    "CUPS is unavailable. Could not inspect the printer during removal.",
                    file=sys.stderr,
                )
                return
            if retry == 19:
                raise
            time.sleep(0.25)
    command = ["lpadmin", "-h", local_server()]
    if remove:
        if state == "owned":
            execute(*command, "-x", QUEUE)
        return
    if state == "conflict":
        raise SetupError(
            "A different printer already uses the name ChatGPT. It was left untouched."
        )
    if state == "owned":
        return
    # Replace only our exact 0.1 queue, in place. Preserve the user's default.
    execute(
        *command,
        "-p",
        QUEUE,
        "-E",
        "-v",
        URI,
        "-P",
        PPD,
        "-D",
        QUEUE,
        "-L",
        OWNER,
        "-o",
        "printer-is-shared=false",
        "-o",
        "printer-error-policy=abort-job",
        "-u",
        "allow:all",
    )
    if queue_state() != "owned":
        raise SetupError("CUPS could not verify the ChatGPT printer.")


def maintain(operation):
    if os.geteuid() != 0:
        raise SetupError("System integration is managed by the installed package.")
    from gpt_printer import menu

    remove = operation == "remove-system"
    menu.sync(remove=remove)
    if operation != "sync-desktop":
        configure_queue(remove=remove)


def automation_ready():
    return CLI.is_file() and run(CLI, "probe", timeout=30).returncode == 0


def menu_installed():
    return (
        OVERLAY.is_file()
        and not OVERLAY.is_symlink()
        and "Exec=/usr/bin/gpt-printer --desktop-entry"
        in OVERLAY.read_text(encoding="utf-8")
    )


def check_integration():
    if not MAINTAIN.is_file() or not scheduler_active() or queue_state() != "owned":
        raise SetupError(
            "Printer registration is incomplete. Check systemctl status gpt-printer-configure.service."
        )
    if not menu_installed():
        raise SetupError(
            "The ChatGPT printer is installed, but its menu integration is missing. "
            "Check for a custom or unsupported ChatGPT desktop entry."
        )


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
    # A previous release can already have all its dependencies installed.
    if "gpt-printer" not in missing and CLI.is_file():
        version = run(CLI, "--version").stdout.strip()
        if version.startswith("gpt-printer 0.1."):
            missing.append("gpt-printer")
    record(
        "admin",
        "ok" if not missing or executable("sudo") else "blocked",
        "Package installation may require sudo"
        if missing
        else "No administrator action needed",
    )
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
        "Active" if active else "Package installation starts the local CUPS scheduler",
    )
    state = queue_state() if active and executable("lpstat") else "unknown"
    record(
        "queue",
        {"owned": "ok", "conflict": "blocked"}.get(state, "pending"),
        f"{QUEUE} {state}",
    )
    integrated = menu_installed()
    record(
        "menu",
        "ok" if integrated else "pending",
        "ChatGPT menu integration installed"
        if integrated
        else "Waiting for the standard ChatGPT menu entry",
    )
    automation = chat and session and not missing and automation_ready()
    record(
        "automation",
        "ok" if automation else "pending",
        "Desktop integration ready"
        if automation
        else "Open ChatGPT from the applications menu",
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=(
            "setup",
            "doctor",
            "configure-system",
            "remove-system",
            "sync-desktop",
        ),
        nargs="?",
        default="setup",
    )
    parser.add_argument(
        "--json", action="store_true", help="Machine-readable doctor output"
    )
    args = parser.parse_args()
    if args.json and args.command != "doctor":
        parser.error("--json is only valid with doctor")
    try:
        if args.command in ("configure-system", "remove-system", "sync-desktop"):
            maintain(args.command)
            return 0
        pm, missing, checks = preflight()
        ready = check_report(checks, args.json)
        if args.command == "doctor":
            return 0 if ready else 1
        if ready:
            print("GPT Printer is already configured.")
            return 0
        if any(check["status"] == "blocked" for check in checks.values()):
            raise SetupError("Resolve the blocked checks before installing.")
        if missing:
            if "gpt-printer" in missing:
                print(
                    f"Use the signed {pm} repository at {BASE} with fingerprint {FINGERPRINT}."
                )
            print(
                "Installing enables local CUPS, adds the ChatGPT printer and integrates the ChatGPT menu entry."
            )
            if not confirm(
                "Refresh package metadata and install or upgrade the listed packages?"
            ):
                return 1
            execute("sudo", "-v")
            install_packages(pm, missing)
        elif any(checks[key]["status"] != "ok" for key in ("queue", "cups", "menu")):
            if not confirm(
                "Start local CUPS and repair the ChatGPT printer and menu entry?"
            ):
                return 1
            execute("sudo", MAINTAIN, "configure")
        check_integration()
        print(
            "If ChatGPT was running, quit it once. Open ChatGPT from your applications menu and choose ChatGPT in the print dialog."
        )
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
