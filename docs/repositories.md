# Installing from the package repositories

The [installer](install.md) configures APT or DNF automatically. To manage
the [signed repositories](https://alfanick.github.io/gpt-printer/) yourself,
verify the key and follow the instructions for your distribution. Install
the [native ChatGPT app](https://learn.chatgpt.com/docs/linux/linux-app) first.

Installing or upgrading the package starts CUPS and registers the printer.
If ChatGPT was running, quit it once and reopen **ChatGPT** from the
applications menu. You can then [print a test page](install.md#print-your-first-page).
APT and DNF handle updates through their normal upgrade commands.

## Verify the signing key

Use a temporary directory. Before installing the public key, check that it
has exactly one primary key with the following fingerprint, also pinned in
[`setup.sh`](../setup.sh).

`38DC8508FD377CE31C053101AFD5A66B4C8ECA9B`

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

## Direct package downloads

For a one-time install, download the DEB or RPM and its matching `.deb.asc`
or `.rpm.asc` from the [same release](https://github.com/alfanick/gpt-printer/releases/latest).
Place them in the temporary directory with the verified `signing-key.asc`.
Releases also include `SHA256SUMS` and its signature `SHA256SUMS.asc`.

```sh
gpg --dearmor --output release.gpg signing-key.asc
```

Use the matching pair of commands. Only install if verification succeeds.

**Debian, Ubuntu and Mint**

```sh
gpgv --keyring "$PWD/release.gpg" gpt-printer_*.deb.asc gpt-printer_*.deb &&
  sudo apt install ./gpt-printer_*.deb
```

**Fedora**

```sh
gpgv --keyring "$PWD/release.gpg" gpt-printer-*.rpm.asc gpt-printer-*.rpm &&
  sudo dnf install ./gpt-printer-*.rpm
```

Direct installs leave your repository configuration unchanged. Download a
new package for each update or enable the repository above.

## Removal

Finish any drafts that depend on local files. Optionally run
`gpt-printer clean` to delete staged copies before removal. Your package
manager removes the managed printer and menu integration. It leaves CUPS
available to other printers. On APT and DNF, the first command removes the
package. The remaining commands also remove the project’s update source.

**APT**

```sh
sudo apt remove gpt-printer
sudo rm /etc/apt/sources.list.d/gpt-printer.sources /etc/apt/keyrings/gpt-printer.asc
sudo apt update
```

**DNF**

```sh
sudo dnf remove gpt-printer
sudo rm /etc/yum.repos.d/gpt-printer.repo /etc/pki/rpm-gpg/RPM-GPG-KEY-gpt-printer
```

**Arch**

```sh
sudo pacman -R gpt-printer
```
