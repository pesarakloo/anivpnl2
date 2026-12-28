#!/usr/bin/env bash
# Bootstrap Ani VPN from the official repository. Review this script before running as root.
set -Eeuo pipefail
umask 077
export LANG=C.UTF-8 LC_ALL=C.UTF-8 LANGUAGE=en
REPO_URL='https://codeload.github.com/pesarakloo/anivpnl2/tar.gz/refs/heads/main'
usage() {
  cat <<'HELP'
Ani VPN - Ubuntu 24.04 LTS Installer

Interactive installation:
  sudo bash setup-en.sh

Installation with preselected host (administrator credentials are still prompted):
  sudo bash setup-en.sh --host YOUR_PUBLIC_IP --fresh-server

Optional arguments:
  --port 8443
  --wan eth0
  --tls-cert /absolute/fullchain.pem --tls-key /absolute/privkey.pem
  --ssl-email EMAIL    Request a Let’s Encrypt certificate at installation
  --update            Upgrade an existing supported Ani VPN installation
  --finish            Recheck an existing installation and print panel information
  --legacy-dh2     legacy client compatibility testing only (not recommended)
  --resume         Continue an interrupted installation from the RADIUS checkpoint
  --help
HELP
}
args=("$@")
has_host=0
has_confirmation=0
resume=0
update=0
finish=0
for ((i=0;i<${#args[@]};i++)); do
  case "${args[i]}" in
    --help|-h) usage; exit 0 ;;
    --host|--port|--wan|--tls-cert|--tls-key|--ssl-email)
      if (( i+1 >= ${#args[@]} )) || [[ "${args[i+1]}" == --* || -z "${args[i+1]}" ]]; then
        printf 'Missing value for option %s.\n' "${args[i]}" >&2
        exit 2
      fi
      [[ "${args[i]}" != '--host' ]] || has_host=1
      i=$((i+1))
      ;;
    --legacy-dh2) ;;
    --fresh-server) has_confirmation=1 ;;
    --resume) resume=1 ;;
    --update) update=1 ;;
    --finish) finish=1 ;;
    *) printf 'Unknown option: %s\n' "${args[i]}" >&2; usage; exit 2 ;;
  esac
done
[[ $EUID -eq 0 ]] || { echo 'Run this installer as root or with sudo.' >&2; exit 1; }
[[ -r /etc/os-release ]] || { echo 'Unable to detect the operating system.' >&2; exit 1; }
# shellcheck source=/dev/null
source /etc/os-release
[[ ${ID:-} == ubuntu && ${VERSION_ID:-} == 24.04 ]] || { echo 'Only Ubuntu 24.04 LTS is supported.' >&2; exit 1; }
if (( update || finish )); then
  [[ ${#args[@]} == 1 && -f /etc/anivpn/app.env ]] || { echo "Use --update or --finish alone on an existing installation."; exit 1; }
fi
if (( ! resume && ! update && ! finish )) && [[ -e /opt/anivpn || -e /etc/anivpn ]]; then
  echo 'An existing or incomplete Ani VPN installation was found. Inspect it before continuing.' >&2
  exit 1
fi
printf '\nAni VPN - English Automated Installer (EN)\nUbuntu 24.04 LTS | L2TP/IPsec\n\n'
if (( ! has_host && ! resume && ! update && ! finish )); then
  if ! read -r -p 'Enter the public IPv4 address or VPN domain: ' host </dev/tty; then
    echo 'No IP address or domain provided. Use the --host option.' >&2
    exit 2
  fi
  [[ "$host" =~ ^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$ ]] || { echo 'Invalid IP address or domain.' >&2; exit 2; }
  args+=(--host "$host")
fi
if (( ! has_confirmation && ! resume && ! update && ! finish )); then
  printf 'This installer is for a fresh, dedicated server only. It modifies VPN, database, and network settings.\n'
  if ! read -r -p 'Have you taken a server snapshot and approved these changes? Type yes to continue: ' answer </dev/tty || [[ "${answer,,}" != yes ]]; then
    echo 'Installation cancelled.'
    exit 1
  fi
  args+=(--fresh-server)
fi
if ! command -v curl >/dev/null || ! command -v tar >/dev/null; then
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends curl tar ca-certificates
fi
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
printf 'Downloading the project source from GitHub...\n'
curl --fail --show-error --silent --location --proto '=https' --tlsv1.2 --retry 3 --connect-timeout 20 --max-time 300 --output "$work/source.tar.gz" "$REPO_URL"
tar -xzf "$work/source.tar.gz" --directory "$work" --no-same-owner --no-same-permissions
src="$work/anivpnl2-main"
for file in install.sh requirements.txt app/schema.sql web/index.html deploy/firewall.sh; do
  [[ -f "$src/$file" ]] || { printf 'Required file not found: %s\n' "$file" >&2; exit 1; }
done
if (( update )); then
  bash "$src/upgrade.sh"
else
  printf 'Starting the main installer...\n'
  bash "$src/install.sh" "${args[@]}"
fi
