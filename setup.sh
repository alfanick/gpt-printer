#!/usr/bin/env bash
# Run as your desktop user. "bash setup.sh doctor" only checks compatibility.
gpt_printer_setup() (
    set -euo pipefail
    readonly fingerprint=38DC8508FD377CE31C053101AFD5A66B4C8ECA9B
    readonly base=https://github.com/alfanick/gpt-printer/releases/latest/download

    for tool in curl gpg awk sha256sum mktemp /usr/bin/python3; do
        if ! command -v "$tool" >/dev/null; then
            echo "GPT Printer needs $tool. Install it with your package manager first." >&2
            exit 1
        fi
    done

    work=$(mktemp -d)
    trap 'rm -rf -- "$work"' EXIT
    (
        cd "$work"
        umask 077
        echo "Downloading and verifying the GPT Printer installer..." >&2
        for asset in signing-key.asc SHA256SUMS SHA256SUMS.asc gpt-printer-setup.py; do
            curl -qfsSL --proto '=https' --proto-redir '=https' --retry 3 \
                --connect-timeout 10 --max-time 60 -o "$asset" "$base/$asset"
        done
        # Only accept a signature made by the pinned primary or a signing subkey.
        gpg_cmd=(gpg --no-options --homedir "$PWD" --batch --quiet --no-auto-key-retrieve)
        "${gpg_cmd[@]}" --dearmor -o release.gpg signing-key.asc
        gpg_cmd+=(--no-default-keyring --keyring "$PWD/release.gpg")
        if ! "${gpg_cmd[@]}" --status-fd 1 --verify SHA256SUMS.asc SHA256SUMS 2>verify.log |
            awk -v pin="$fingerprint" '$2=="VALIDSIG" && $NF==pin {ok=1} END {exit !ok}'; then
            echo "Invalid release signature. Expected key $fingerprint." >&2
            exit 1
        fi
        awk '$2=="gpt-printer-setup.py" {print $1 "  gpt-printer-setup.py"}' SHA256SUMS |
            sha256sum --check --strict --quiet
    ) </dev/null

    # When piped to bash, read confirmations from the terminal, never the script.
    case ${1:-setup} in
        doctor|-h|--help) /usr/bin/python3 -I "$work/gpt-printer-setup.py" "$@" </dev/null ;;
        *)
            if ! { exec 3</dev/tty; } 2>/dev/null; then
                echo "Run setup from a desktop terminal so you can review the changes." >&2
                exit 1
            fi
            /usr/bin/python3 -I "$work/gpt-printer-setup.py" "$@" <&3 3<&-
            ;;
    esac
)
gpt_printer_setup "$@"
