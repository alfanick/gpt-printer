# gpt-printer

**Print anything to ChatGPT on Linux.** Press **Ctrl+P** in a browser, mail client or document viewer, choose **ChatGPT**, and send the printed pages to your Dot or a conversation. No separate API key required.

[![CI](https://github.com/alfanick/gpt-printer/actions/workflows/ci.yml/badge.svg)](https://github.com/alfanick/gpt-printer/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/alfanick/gpt-printer)](https://github.com/alfanick/gpt-printer/releases)
[![MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[Website](https://alfanick.github.io/gpt-printer/) · [Install](https://alfanick.github.io/gpt-printer/#install) · [FAQ](https://alfanick.github.io/gpt-printer/#faq)

![Print to ChatGPT dialog showing a three-page Lake Lucerne guide, a preview, and an optional instruction for My Dot](docs/screenshot.png)

## Install

Install the [ChatGPT desktop app](https://learn.chatgpt.com/docs/linux/linux-app) and sign in. On **Ubuntu, Linux Mint, Debian or Fedora**, run this in a terminal as your regular desktop user.

```sh
curl -fsSL https://alfanick.github.io/gpt-printer/setup.sh | bash
```

The [script](setup.sh) checks your system and asks before adding the signed APT or DNF repository and installing packages. Installation starts CUPS, adds the **ChatGPT** printer and integrates with the usual **ChatGPT** menu entry. Your package manager handles updates.

If ChatGPT was already running, quit it once and reopen **ChatGPT** from your applications menu. That’s it.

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

Keep local drafts' files until you finish sending them. Run `gpt-printer clean` to delete staged files or let them expire at logout. The printer is local and unshared. Other processes on your machine can submit jobs, so always check the preview before continuing.

## Troubleshooting

Run `gpt-printer doctor` to check dependencies, the printer and the desktop connection. If a handoff fails, open the sidebar, check your draft and refresh the chooser. Run `gpt-printer queue` to reopen pending jobs. The app never automatically retries a submission.

[Remove the package](docs/repositories.md#removal) to remove the printer and its menu integration. Other printers and the official ChatGPT installation stay in place.

## How it works

A local CUPS backend hands the PDF to your desktop session. A GTK 4 chooser uses Poppler to render previews. The standard ChatGPT menu entry starts OpenAI’s app through a background helper. It uses a private Chromium pipe to control the visible composer. No extra network listener is needed. Local thread search uses the Codex app server.

When ChatGPT updates its menu entry, the package refreshes its local copy. OpenAI’s files stay untouched. If the new entry is incompatible, the menu falls back to launching ChatGPT without print support.

This is an independent [MIT-licensed](LICENSE) project, unaffiliated with OpenAI. The desktop controls can change between app versions. If the destination or attachments cannot be verified, the app stops the handoff.

[Development and testing](docs/development.md) · [Release pipeline and signing](docs/maintainers.md)
