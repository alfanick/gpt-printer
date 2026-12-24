# Development and testing

## Try it locally

Use a graphical Linux session with system Python 3.11 or later. The two
third-party Python imports are `gi` (PyGObject) and `cairo` (pycairo). The
[Python requirements](../requirements.txt) document the bindings. Install
them through your distribution so they match GTK and the system interpreter.
The installer itself only uses the Python standard library.

**Debian, Ubuntu and Mint**

```sh
sudo apt install python3 python3-gi python3-cairo python3-gi-cairo gir1.2-gtk-4.0 \
  gir1.2-gdkpixbuf-2.0 gir1.2-atspi-2.0 poppler-utils cups cups-client cups-filters cups-ipp-utils
```

**Fedora**

```sh
sudo dnf install python3 python3-gobject python3-cairo gtk4 gdk-pixbuf2 \
  gobject-introspection at-spi2-core poppler-utils cups cups-client cups-filters \
  cups-printerapp cups-ipptool
```

**Arch Linux**

```sh
sudo pacman -S --needed python python-gobject python-cairo gtk4 gdk-pixbuf2 \
  at-spi2-core poppler cups cups-filters
```

From the project root, open a document directly. You can preview it and
cancel with no ChatGPT connection or printer installation.

```sh
/usr/bin/python3 -m gpt_printer open docs/screenshot.png
```

For a live handoff, quit ChatGPT normally, start
`/usr/bin/python3 -m gpt_printer launch` and leave it running. In a second
terminal, run `/usr/bin/python3 -m gpt_printer probe` and repeat the open
command. Select **Attach** to test a draft. This can upload the test file to
your signed-in account. Printer registration uses the installed package.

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
git diff --check
```

The IPP test uses a temporary receiver, an ephemeral loopback port and an
isolated spool. It does not create a system print queue. The GUI suite tests
queue behavior using a simulated desktop connection.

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
    -v "$PWD/scripts/check-install:/check-install:ro" "$image" bash /check-install
done
```

The package manager installs with optional dependencies disabled. The smoke
test imports the installed Python modules, checks the required executables,
and converts a generated image into a PDF. The disposable key has no role in
[production releases](maintainers.md).

## Reporting compatibility issues

Include the distribution and architecture, desktop environment, display
server and ChatGPT version. Review `gpt-printer doctor --json` before posting.
Leave out private filenames, documents, conversation IDs and credentials.
For a change to the desktop integration, check draft preservation, account
changes, upload failures and an interrupted send using synthetic documents.
