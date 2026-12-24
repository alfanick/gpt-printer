# Install GPT Printer

GPT Printer adds a **ChatGPT** destination to the desktop print dialog. Run
setup from a graphical terminal as the user who will print. The receiver runs
under that account. The **GPT Printer** launcher opens ChatGPT with print
support and leaves the original ChatGPT launcher intact.

## Before you start

- Install [OpenAI’s ChatGPT desktop app for Linux](https://learn.chatgpt.com/docs/linux/linux-app)
  and sign in. Setup checks for the native package and launcher. A browser
  session alone cannot handle the handoff.
- Setup targets Ubuntu 24.04 and 26.04, Linux Mint 22 and 27, Debian 13,
  Fedora 43 and 44, and current Arch Linux on x86-64 and ARM64. Mint is a
  project target outside OpenAI’s listed distributions. Check that native
  packages are available for your system.
- Use system Python 3.11 or later, a graphical session with user systemd,
  and an account with sudo access for package installation and CUPS
  administration. The downloadable installer also needs GnuPG to verify
  the repository key. Install the distro package `gnupg` on Debian-based
  systems or `gnupg2` on Fedora if `gpg` is missing.
- Reserve local TCP port 8631 on both IPv4 and IPv6. One desktop account
  per machine can own this printer. The queue is private to that account
  and the receiver listens on loopback without advertising on the LAN.
  Other local processes can still connect to the receiver. Review the
  document and destination before attaching or sending.

## Install the package

On Ubuntu, Mint, Debian or Fedora, run the installer in a desktop terminal.
It needs Bash, curl, GnuPG and system Python. Run it without sudo.

```sh
curl -fsSL https://alfanick.github.io/gpt-printer/setup.sh | bash
```

To inspect the script first and run a read-only compatibility check, use
these commands instead.

```sh
curl -fLO https://alfanick.github.io/gpt-printer/setup.sh
less setup.sh
bash setup.sh doctor
bash setup.sh
```

The optional `doctor` command exits with status 1 until setup is complete.
The script checks the signature on the latest [release](https://github.com/alfanick/gpt-printer/releases/latest)
and verifies the SHA-256 checksum of `gpt-printer-setup.py` before running it.
The installer shows missing packages and any conflicts before asking for
permission to configure the signed repository and install dependencies.
It verifies the signing key against the fingerprint embedded in the release,
then uses APT or DNF. Check the fingerprint if DNF asks you to trust the key.

For **Arch Linux**, use the [release PKGBUILD](repositories.md#arch-linux).
[Manual APT and DNF installation](repositories.md) and direct release
packages also work. Installing the package alone leaves the printer
unconfigured. The package manager supplies PyGObject, GTK 4, GdkPixbuf,
AT-SPI, Cairo, Poppler, CUPS, PDF filters and the IPP tools. No pip packages
or virtual environment are needed.

## Connect ChatGPT and register the printer

1. Save anything in progress, then quit ChatGPT normally. Setup never
   terminates a running app.
2. Start **GPT Printer** from the applications menu, or run
   `gpt-printer launch` in a terminal and keep it open. Wait for the
   signed-in ChatGPT window.
3. Run the following commands from another terminal.

```sh
gpt-printer setup
gpt-printer doctor
```

Setup asks before activating CUPS, enabling the user service and adding the
queue. A first run may stop after package installation to let you restart
ChatGPT. Repeat setup when the app is ready. Setup checks both the live
desktop connection and IPP PDF support before registering the queue.

If CUPS was inactive, setup starts the scheduler and enables its socket
for future use. The per-user `gpt-printer.service` runs `ippeveprinter`.
The destination uses `ipp://127.0.0.1:8631/ipp/print` with the driverless
CUPS model. Setup leaves your existing default printer selection alone.
A failed activation rolls back additions from that attempt. Previously
installed packages remain available for a retry.

To test, print a single page to **ChatGPT**. Confirm that the preview shows
the expected page, then cancel without sending. For a direct file test
run `gpt-printer open /path/to/file.pdf`.

## Diagnostics and removal

- `gpt-printer doctor --json` reports platform, packages, session, queue,
  receiver and desktop compatibility. A healthy installation returns
  `"ready": true` and exit status 0.
- If the desktop check fails, launch ChatGPT through **GPT Printer** and
  run `gpt-printer probe`. A changed desktop build may require a GPT
  Printer update.
- For a receiver failure, check `systemctl --user status gpt-printer.service`,
  IPv6 loopback and port 8631. Some builds require system D-Bus and Avahi
  even with discovery disabled. If a job arrived without a dialog, run
  `gpt-printer queue` in the graphical session.
- If another printer owns the name or address, setup stops. Inspect
  `lpstat -v` before changing any existing destination.

Run `gpt-printer uninstall` while the package and local CUPS scheduler are
still available. It removes the managed queue, user service and intake hook.
It leaves the shared CUPS installation and system services in place.
Use `gpt-printer clean` to remove staged jobs after finishing any drafts that
use them. See [package and repository removal](repositories.md#removal)
for the remaining optional cleanup.
