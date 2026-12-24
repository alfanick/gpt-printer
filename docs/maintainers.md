# Releases and package repositories

[CI and release](../.github/workflows/ci.yml) tests pull requests, pushes to
`main`, version tags, manual runs and a weekly schedule. A version increase on
`main`, a matching `vX.Y.Z` tag on a commit from `main`, or a manual **publish**
can release a build. The initial push of a new project skips publication.

## One-time GitHub setup

1. Protect `main` with pull request review and checks. Require review for
   changes to workflows, packaging, setup and release scripts. Keep the default
   workflow token read-only. Protect `v*` tags and enable immutable releases.
2. Under **Settings → Pages → Build and deployment**, choose **GitHub Actions**.
   Allow the `github-pages` and `signing` environments to deploy only from the
   `main` branch and `v*.*.*` tags. Limit who can push either ref. A workflow
   on an allowed ref can use the environment secrets.
   Configure trusted reviewers for `signing` where possible. Approve both the
   package-signing and index-signing jobs when using required reviewers.
3. Create a dedicated OpenPGP release key on a trusted machine. Keep the
   primary key and revocation certificate offline. The following commands
   create a certification key and a signing subkey. Replace `FPR` with the
   uppercase 40-character primary fingerprint shown by GnuPG.

   ```sh
   gpg --quick-generate-key 'GPT Printer release signing' rsa3072 cert 3y
   gpg --fingerprint 'GPT Printer release signing'
   FPR=YOUR_PRIMARY_FINGERPRINT
   gpg --quick-add-key "$FPR" rsa3072 sign 1y
   gpg --armor --export-secret-subkeys "$FPR" | gh secret set GPG_PRIVATE_KEY --env signing
   gh secret set GPG_PASSPHRASE --env signing
   gh variable set GPG_FINGERPRINT --env signing --body "$FPR"
   ```

   Supply the signing passphrase interactively. Keep private material out of
   the checkout, logs and repository-level secrets. Record the fingerprint
   in `setup.sh` and [the installation instructions](repositories.md) before
   publishing. Renew the signing subkey before expiry and export
   all signing subkeys under the same primary fingerprint. Changing the primary
   requires a planned client key transition and retaining verification keys
   for old manifests.
4. For an initial release, run **publish** on the tested commit on `main`.
   The workflow creates a signed tag. It publishes the release only after
   uploading all assets to a draft. Enable immutable releases before publishing
   to protect the published tag and files. This setting affects future releases.

   The release assets include `setup.sh`, a pinned Python installer,
   `.deb`, `.rpm`, Arch `PKGBUILD`, source archive, public key, checksums
   and detached signatures for the checksum manifest, DEB and RPM. Verify that the first [Pages deployment](https://alfanick.github.io/gpt-printer/)
   serves the fingerprint you recorded. Test the [install commands](repositories.md)
   from a clean machine before announcing a release.

The production settings above assume `alfanick/gpt-printer` with its default
Pages URL. Fork maintainers should update the URLs in packaging, the installer,
repository generator and documentation before enabling releases.

## Routine releases and recovery

Bump `__version__` in `gpt_printer/__init__.py` to a stable `X.Y.Z`. Add
`docs/releases/vX.Y.Z.md` for curated notes or let GitHub generate them.
On `main`, the workflow signs and attests the tested packages, uploads
them to a draft and publishes the matching `vX.Y.Z` tag with the release.
A direct tag push runs the same checks and keeps the existing tag, so sign
it before pushing. Pick one trigger per release.
The tag must match the Python, DEB, RPM and Arch versions. To fix a
published build, increase the version.

The **registry** job verifies the signed release, publishes all release files
as an OCI artifact in GitHub Packages and compares a fresh download byte
for byte. The job uses only the workflow token with package write access.
It has no access to the private signing key. After the first push, review
the [package visibility](https://github.com/users/alfanick/packages/container/gpt-printer/settings).
For a public copy, select **Public**. Once available, download it with
`oras pull ghcr.io/alfanick/gpt-printer:v0.2.0`. The immutable GitHub Release
is the source of record. Check the signatures after downloading from a mirror.

The **repositories** job downloads signed manifests and package assets
for every stable version from GitHub Releases. It verifies each package before
rebuilding a complete Pages artifact. The newest verified release supplies
the public `setup.sh`. APT gets a flat archive with signed
`InRelease` and `Release.gpg`. DNF gets signed RPMs and signed `repomd.xml`.
This preserves old package URLs across deployments. Monitor the
[Pages size and bandwidth limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)
as releases accumulate.

- If release creation fails, rerun **publish** from the same revision. An
  existing draft for that commit can be completed. A published version
  causes only a repository rebuild.
- For failed Pages deployments or repository repairs use **rebuild** on
  `main`. A failed signature or digest check stops the deployment. Investigate
  the affected asset instead of replacing the published release.
- On a suspected key compromise, disable deployments, revoke the key, notify
  users, and arrange an independently verified replacement before resuming.

## GitHub Pages

Edit the landing page in [web](../web/). Preview it from the repo root with
Bash and Python 3. No signing keys or package tools are needed.

```sh
scripts/repositories --preview build/preview
python3 -m http.server --bind 127.0.0.1 --directory build/preview 8000
```

Open `http://127.0.0.1:8000/`. Rerun the first command after
edits. The preview uses the source version and the public fingerprint in
`setup.sh`. Local package downloads and repository metadata are available
in the full `build/test-site` build described below.

After the first stable release, changes to `web/`, `docs/screenshot.png` or
`scripts/repositories` on `main` trigger a Pages rebuild after CI passes.
This keeps the page, installer and both repositories in a single deployment.
The live page uses the latest verified stable release and the public signing
fingerprint. A page update alone leaves the release version unchanged.

## Local package checks

Use a disposable Ubuntu 24.04 builder. Run these commands in a clean checkout
because the Arch source is taken from `git archive HEAD`.

```sh
sudo apt install rpm createrepo-c apt-utils dpkg-dev gnupg git python3 file
scripts/package
scripts/check-repositories
docker run --rm -v "$PWD/build/test-site:/repo:ro" -v "$PWD/dist:/dist:ro" \
  -v "$PWD/scripts/check-install:/check-install:ro" ubuntu:24.04 bash /check-install
```

The check creates a disposable key, verifies the signed release and both
repositories, then deliberately corrupts a test copy to confirm rejection.
It also builds a synthetic `0.0.0` DEB and RPM in a temporary directory and
signs them with the same test key. The APT and DNF jobs install the current
package, switch to that fixture, then upgrade through the package manager.
They assert the installed CLI version after each operation. The fixture is
excluded from release assets and Pages. For a single-version repository,
`scripts/check-install` just verifies the clean installation.

Use a fresh output directory for each run. The matrix installs in Ubuntu
24.04 and 26.04, Debian 13, Fedora 43 and 44, and rolling Arch containers.
Debian also runs on an ARM64 runner. These are installation checks. Before
release, manually test CUPS, user services, desktop launch, real file attachments
and destination verification in logged-in desktop sessions on X11 and Wayland.
CI uses isolated fixtures and never signs in to ChatGPT.
