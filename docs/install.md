# Install GPT Printer

The package adds **ChatGPT** to your print dialog. It enables and starts
local CUPS even if it was stopped, registers the printer and integrates with
the usual **ChatGPT** menu entry. There is no separate app to open.

## Before you start

- Install [OpenAI’s ChatGPT desktop app for Linux](https://learn.chatgpt.com/docs/linux/linux-app)
  and sign in. You need the native app with its standard desktop entry.
- Use a graphical Linux session with systemd, a user session manager and
  system Python 3.11 or later. The installer targets Ubuntu 24.04 and 26.04,
  Mint 22 and 27, Debian 13, Fedora 43 and 44, and Arch Linux on x86-64 or
  ARM64 where the ChatGPT package is available.
- Package installation requires administrator access. Printing runs under
  your desktop account without sudo.

## Install

On Ubuntu, Mint, Debian or Fedora, run this in a desktop terminal as your
regular user. The installer needs Bash, curl, GnuPG and Python.

```sh
curl -fsSL https://alfanick.github.io/gpt-printer/setup.sh | bash
```

The script verifies the signed release manifest and the installer’s checksum.
Review the compatibility summary and confirm the package changes. APT or DNF
installs the dependencies and handles future updates.

To inspect the installer first, use the following commands instead.
The read-only check returns status 1 while any check is pending or blocked.

```sh
curl -fLO https://alfanick.github.io/gpt-printer/setup.sh
less setup.sh
bash setup.sh doctor
bash setup.sh
```

You can also use [APT, DNF or a downloaded package](repositories.md).
On **Arch Linux**, use the [release PKGBUILD](repositories.md#arch-linux).
All installation paths configure the same printer automatically.

## Print your first page

1. If ChatGPT was running during installation, quit it completely once.
   Open **ChatGPT** from your applications menu.
2. Press **Ctrl+P** in Firefox or another app and choose **ChatGPT**.
3. Check the preview, signed-in account and destination. **Cancel** deletes
   the staged job. **Attach** can upload the file to your account even if
   you leave the message as a draft. **Send** also submits the message.

The printer is available to local users and is unshared. Print jobs use
the CUPS username to find a desktop session. Always review unexpected jobs.
Copies stay in your private login directory until cleanup or the end of the
session. Local drafts may still need them. CUPS has its own history and
retention settings.

## Troubleshooting

- **Firefox shows no printers.** Reopen the print dialog and try **Print
  using the system dialog**. Check that `lpstat -r` reports a running scheduler
  and `lpstat -v ChatGPT` shows `gpt-printer:/`. If they do, restart Firefox
  to refresh its printer list.
- **The printer is missing system-wide.** Check
  `systemctl status cups.service gpt-printer-configure.service`. Installation
  respects administrator masks and service policy. An unrelated printer
  named ChatGPT is left untouched.
- **ChatGPT is open but unavailable.** Direct launches of `/usr/bin/chatgpt`,
  custom shortcuts and autostart can bypass print support. Quit the app,
  reopen it from the applications menu and run `gpt-printer probe`.
  Custom desktop entries are preserved and may take precedence.
- **The print dialog never appeared.** Run `gpt-printer queue` in the same
  desktop session to review pending jobs.

Run `gpt-printer doctor --json` for a read-only report. A fully working
installation with ChatGPT open returns `"ready": true` and status 0.
For cleanup, see [removing the package](repositories.md#removal).
