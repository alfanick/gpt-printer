# gpt-printer

**Print anything to ChatGPT on Linux.** Press **Ctrl+P** in a browser, mail client or document viewer, choose **ChatGPT**, and send the printed pages to your Dot or a conversation. No separate API key required.

[![CI](https://github.com/alfanick/gpt-printer/actions/workflows/ci.yml/badge.svg)](https://github.com/alfanick/gpt-printer/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/alfanick/gpt-printer)](https://github.com/alfanick/gpt-printer/releases)
[![MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

![Print to ChatGPT dialog showing a three-page Lake Lucerne guide, a preview, and an optional instruction for My Dot](docs/screenshot.png)

## Install

Install the [official ChatGPT desktop app](https://learn.chatgpt.com/docs/linux/linux-app) and sign in. Run setup as your regular desktop user.

**Before the first release**, [try the chooser from source](docs/development.md#try-it-locally). The following installer and signed repositories become available with the first [published release](https://github.com/alfanick/gpt-printer/releases).

For **Ubuntu, Linux Mint, Debian and Fedora**, download the setup helper and review its compatibility report.

```sh
curl -fLO https://github.com/alfanick/gpt-printer/releases/latest/download/gpt-printer-setup.py
/usr/bin/python3 -I gpt-printer-setup.py
```

Setup checks your system and asks before installing packages or enabling services. Once installed, quit ChatGPT and open **GPT Printer** from your applications menu. This launches ChatGPT with print support. Finish registration in your terminal.

```sh
gpt-printer setup
```

Use **GPT Printer** to launch ChatGPT whenever you want to print to it. The original launcher stays in place.

[Manual APT and DNF setup](docs/repositories.md) · [Arch Linux](docs/repositories.md#arch-linux) · [Requirements and removal](docs/install.md)

## Print a document

1. Select **ChatGPT** in your print dialog. Set the page range as usual.
2. Review the preview. Keep a single **PDF** or choose **PNG** for one image per page.
3. Choose **My Dot**, a new chat, the current ChatGPT conversation, a conversation link, or a local Work or Codex thread. Add instructions if you like.
4. Choose **Attach** to leave a draft or **Send** to submit it.

Try it without printing with `gpt-printer open document.pdf`. PNG and JPEG files work too.

## Compatibility

The packages target Ubuntu 24.04 and 26.04 LTS, Mint 22 and 27, Debian 13, Fedora 43 and 44, and current Arch Linux. The desktop integration has been exercised on Linux Mint 27 with Cinnamon, X11 and ChatGPT 26.1218.51550 in English. Container checks cover package installation and runtime dependencies. Other desktop environments, languages, Wayland and ARM64 still need live validation.

## Privacy

The chooser stages documents in your private login-session directory. **Attach** can upload files to ChatGPT immediately, even before you send the message. **Cancel** discards a pending job. CUPS and ChatGPT manage their own copies separately.

Keep local drafts' files until you finish sending them. Run `gpt-printer clean` to delete staged files or let them expire at logout. The receiver is restricted to loopback. Other processes on the machine can submit print jobs, so check the preview before continuing.

## Troubleshooting

Run `gpt-printer doctor` to check dependencies, the printer and the desktop connection. If a handoff fails, open the sidebar, check your draft and refresh the chooser. Run `gpt-printer queue` to reopen pending jobs. The app never automatically retries a submission.

To remove the printer, run `gpt-printer uninstall` before [removing the package](docs/repositories.md#removal).

## How it works

CUPS forwards the printed pages to a local IPP receiver. A Python and GTK 4 chooser uses Poppler to render previews. The launcher controls the visible ChatGPT composer through an inherited Chromium automation pipe. It opens no remote debugging port. Local thread search uses the Codex app server.

This is an independent [MIT-licensed](LICENSE) project, unaffiliated with OpenAI. The desktop controls can change between app versions. If the destination or attachments cannot be verified, the app stops the handoff.

[Development and testing](docs/development.md) · [Release pipeline and signing](docs/maintainers.md)
