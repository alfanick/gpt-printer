# Development and testing

## How printing works

1. Package hooks enable local CUPS and `gpt-printer-configure.service`. The
   service registers an unshared `ChatGPT` queue at `gpt-printer:/`, or migrates
   the managed 0.1 queue in place. Existing defaults and unrelated queues
   are preserved. Offline installs configure the printer at the next boot.
2. CUPS 2 and `cups-filters` apply the selected page range and layout using
   [ChatGPT.ppd](../packaging/ChatGPT.ppd). The root-only
   [backend](../gpt_printer/backend.py) checks the job owner and drops
   privileges before staging a PDF in `/run/user/<uid>/gpt-printer/jobs`.
   It starts `gpt-printer-queue@<job-id>.service` in that user's session.
   A lock serializes the choosers. There is no permanent IPP receiver or
   additional listening port.
3. [Menu integration](../gpt_printer/menu.py) mirrors
   `/usr/share/applications/chatgpt.desktop` under
   `/usr/local/share/applications/chatgpt.desktop` using the same desktop ID.
   `gpt-printer-desktop.path` watches for vendor updates. The managed entry
   starts the official `/usr/bin/chatgpt` with a private automation pipe.
   The chooser communicates with the bridge through a same-user Unix socket.
   Custom entries are preserved. Direct CLI and autostart launches can
   bypass the bridge.

## Try it locally

Use a graphical Linux session with system Python 3.11 or later. The two
third-party Python imports are `gi` (PyGObject) and `cairo` (pycairo). The
[Python requirements](../requirements.txt) document the bindings. Install
them through your distribution so they match GTK and the system interpreter.
The installer itself only uses the Python standard library.

**Debian, Ubuntu and Mint**

```sh
sudo apt install systemd python3 python3-gi python3-cairo python3-gi-cairo \
  gir1.2-gtk-4.0 gir1.2-gdkpixbuf-2.0 gir1.2-atspi-2.0 poppler-utils \
  cups cups-client cups-filters
```

**Fedora**

```sh
sudo dnf install systemd python3 python3-gobject python3-cairo gtk4 gdk-pixbuf2 \
  gobject-introspection at-spi2-core libglvnd-gles poppler-utils \
  cups cups-client cups-filters
```

**Arch Linux**

```sh
sudo pacman -S --needed systemd python python-gobject python-cairo gtk4 gdk-pixbuf2 \
  at-spi2-core poppler cups cups-filters
```

From the project root, open a document directly. You can preview it and
cancel with no ChatGPT connection or printer installation.

```sh
/usr/bin/python3 -m gpt_printer open docs/screenshot.png
```

For a live handoff, [install the package](install.md) and open **ChatGPT**
from the applications menu. Run `gpt-printer probe` and repeat the preview
command. Use synthetic data. **Attach** can upload the file to your account.

## Checks

From the project root, install Xvfb and xauth, plus Pillow for the screenshot
tool. Set `GPT_PRINTER_CHROMIUM` to a Chrome or Chromium executable to include
the isolated browser fixture tests. These tests use a fresh browser profile
and a local HTML document. They never connect to ChatGPT.

```sh
export GPT_PRINTER_CHROMIUM="$(command -v chromium)"
xvfb-run -a /usr/bin/python3 -m unittest discover -s tests -v
ruff check .
ruff format --check .
mypy --ignore-missing-imports --follow-imports=skip gpt_printer
cupstestppd packaging/ChatGPT.ppd
/usr/bin/python3 tools/check_docs.py
git diff --check
```

Unit tests simulate privilege changes and desktop activation. They leave
your CUPS configuration alone.

## Package tests with rootless Podman

Use a clean committed checkout. The Arch source archive comes from Git HEAD.
The following builds disposable signed repositories and uses them inside
fresh Debian and Fedora containers. The host's package sources stay unchanged.

```sh
out=$(mktemp -d)
podman run --rm -v "$PWD:/src:ro" -v "$out:/out:Z" docker.io/library/ubuntu:24.04 bash -ec '
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    git rpm file apt-utils dpkg-dev createrepo-c gnupg python3
  cp -a /src /tmp/project
  cd /tmp/project
  scripts/package
  scripts/check-repositories
  cp -R dist build/test-site /out/
'
for image in docker.io/library/debian:13 registry.fedoraproject.org/fedora:44; do
  podman run --rm -v "$out/test-site:/repo:ro" -v "$out/dist:/dist:ro" \
    -v "$PWD/scripts/check-install:/check-install:ro" \
    -v "$PWD/scripts/check-cups:/check-cups:ro" "$image" \
    bash -ec 'bash /check-install; if [[ $1 == */debian:13 ]]; then bash /check-cups; fi' \
    bash "$image"
done
```

These tests install with optional dependencies disabled, exercise upgrades,
check Python imports and use a real CUPS scheduler to register and remove
the printer. Debian also prints page 2 of a three-page PDF, then checks
the page content, file permissions and pending job with no desktop session.
The disposable key has no role in [production releases](maintainers.md).

## Reporting compatibility issues

Include the distribution and architecture, desktop environment, display
server and ChatGPT version. Review `gpt-printer doctor --json` before posting.
Leave out private filenames, documents, conversation IDs and credentials.
For a change to the desktop integration, check draft preservation, account
changes, upload failures and an interrupted send using synthetic documents.
