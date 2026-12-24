# Installing from the package repositories

The [setup helper](install.md) adds the appropriate repository for you. To manage
it yourself, use the instructions below after the [first stable release](https://github.com/alfanick/gpt-printer/releases).
The [package site](https://alfanick.github.io/gpt-printer/) is generated from
stable GitHub releases. APT and DNF handle future updates.
After installing, [connect ChatGPT and register the printer](install.md#connect-chatgpt-and-register-the-printer).

## Verify the signing key

Use a temporary directory. Download the public key and check its full
fingerprint against the `FINGERPRINT` value in the standalone
`gpt-printer-setup.py` on the latest GitHub release before installing it.
The source tree contains a placeholder until publication.

```sh
cd "$(mktemp -d)"
curl -fLO https://alfanick.github.io/gpt-printer/signing-key.asc
gpg --show-keys --fingerprint signing-key.asc
```

## Debian, Ubuntu and Linux Mint

```sh
sudo install -Dm644 signing-key.asc /etc/apt/keyrings/gpt-printer.asc
curl -fLO https://alfanick.github.io/gpt-printer/gpt-printer.sources
cat gpt-printer.sources
sudo install -m644 gpt-printer.sources /etc/apt/sources.list.d/gpt-printer.sources
sudo apt update
sudo apt install gpt-printer
```

The file should have just these four lines.

```text
Types: deb
URIs: https://alfanick.github.io/gpt-printer/apt/
Suites: ./
Signed-By: /etc/apt/keyrings/gpt-printer.asc
```

## Fedora

```sh
sudo install -Dm644 signing-key.asc /etc/pki/rpm-gpg/RPM-GPG-KEY-gpt-printer
curl -fLO https://alfanick.github.io/gpt-printer/gpt-printer.repo
cat gpt-printer.repo
sudo install -m644 gpt-printer.repo /etc/yum.repos.d/gpt-printer.repo
sudo dnf install gpt-printer
```

Check that the repository points at `https://alfanick.github.io/gpt-printer/rpm/`.
Both `gpgcheck` and `repo_gpgcheck` must be enabled. DNF may prompt twice to
trust the key for package and repository signatures. Verify both fingerprints.

## Arch Linux

Install `base-devel` and download the `PKGBUILD` asset from a stable release.
Read it before running `makepkg` as your regular user. The build downloads the
matching source archive and checks its SHA-256 digest.

```sh
sudo pacman -S --needed base-devel
curl -fLO https://github.com/alfanick/gpt-printer/releases/latest/download/PKGBUILD
less PKGBUILD
makepkg -si
```

For Arch updates repeat the build in a fresh directory.

## Removal

Run `gpt-printer uninstall` as the desktop user **before** removing the package.
If you also wish to remove the update source, use the commands for your system.

**APT**

```sh
sudo apt remove gpt-printer
sudo rm -f /etc/apt/sources.list.d/gpt-printer.sources /etc/apt/keyrings/gpt-printer.asc
sudo apt update
```

**DNF**

```sh
sudo dnf remove gpt-printer
sudo rm -f /etc/yum.repos.d/gpt-printer.repo /etc/pki/rpm-gpg/RPM-GPG-KEY-gpt-printer
```

**Arch**

```sh
sudo pacman -R gpt-printer
```
