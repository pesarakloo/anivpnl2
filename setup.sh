#!/usr/bin/env bash
# Bootstrap Ani VPN from the official repository. Review this script before running as root.
set -Eeuo pipefail
umask 077
REPO_URL='https://codeload.github.com/pesarakloo/anivpnl2/tar.gz/refs/heads/main'
usage() {
  cat <<'HELP'
Ani VPN — راه‌انداز Ubuntu 24.04 LTS

نصب تعاملی:
  sudo bash setup.sh

نصب بدون پرسش (سرور تازه و اختصاصی):
  sudo bash setup.sh --host YOUR_PUBLIC_IP --fresh-server

گزینه‌های اختیاری:
  --port 8443
  --wan eth0
  --tls-cert /absolute/fullchain.pem --tls-key /absolute/privkey.pem
  --legacy-dh2     صرفاً برای آزمون سازگاری کلاینت قدیمی؛ توصیه نمی‌شود
  --help
HELP
}
args=("$@")
has_host=0
has_confirmation=0
for ((i=0;i<${#args[@]};i++)); do
  case "${args[i]}" in
    --help|-h) usage; exit 0 ;;
    --host|--port|--wan|--tls-cert|--tls-key)
      if (( i+1 >= ${#args[@]} )) || [[ "${args[i+1]}" == --* || -z "${args[i+1]}" ]]; then
        printf 'مقدار گزینه %s مشخص نشده است.\n' "${args[i]}" >&2
        exit 2
      fi
      [[ "${args[i]}" != '--host' ]] || has_host=1
      i=$((i+1))
      ;;
    --legacy-dh2) ;;
    --fresh-server) has_confirmation=1 ;;
    *) printf 'گزینه نامعتبر: %s\n' "${args[i]}" >&2; usage; exit 2 ;;
  esac
done
[[ $EUID -eq 0 ]] || { echo 'اسکریپت باید با sudo یا کاربر root اجرا شود.' >&2; exit 1; }
[[ -r /etc/os-release ]] || { echo 'سیستم‌عامل قابل شناسایی نیست.' >&2; exit 1; }
# shellcheck source=/dev/null
source /etc/os-release
[[ ${ID:-} == ubuntu && ${VERSION_ID:-} == 24.04 ]] || { echo 'فقط Ubuntu 24.04 LTS پشتیبانی می‌شود.' >&2; exit 1; }
if [[ -e /opt/anivpn || -e /etc/anivpn ]]; then
  echo 'نصب قبلی یا ناقص Ani VPN وجود دارد. ابتدا وضعیت آن بررسی شود.' >&2
  exit 1
fi
printf '\nAni VPN — نصب‌کننده خودکار\nUbuntu 24.04 LTS | L2TP/IPsec\n\n'
if (( ! has_host )); then
  if ! read -r -p 'IP عمومی یا دامنه VPN را وارد کنید: ' host </dev/tty; then
    echo 'IP/دامنه مشخص نشده است؛ از گزینه --host استفاده کنید.' >&2
    exit 2
  fi
  [[ "$host" =~ ^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$ ]] || { echo 'IP یا دامنه نامعتبر است.' >&2; exit 2; }
  args+=(--host "$host")
fi
if (( ! has_confirmation )); then
  printf 'این نصب فقط برای سرور تازه و اختصاصی است و تنظیمات VPN، پایگاه داده و شبکه را تغییر می‌دهد.\n'
  if ! read -r -p 'از سرور Snapshot گرفته‌اید و اجازه نصب می‌دهید؟ برای ادامه YES بنویسید: ' answer </dev/tty || [[ "$answer" != YES ]]; then
    echo 'نصب لغو شد.'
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
printf 'در حال دانلود سورس پروژه از GitHub…\n'
curl --fail --show-error --silent --location --proto '=https' --tlsv1.2 --retry 3 --connect-timeout 20 --max-time 300 --output "$work/source.tar.gz" "$REPO_URL"
tar -xzf "$work/source.tar.gz" --directory "$work" --no-same-owner --no-same-permissions
src="$work/anivpnl2-main"
for file in install.sh requirements.txt app/schema.sql web/index.html deploy/firewall.sh; do
  [[ -f "$src/$file" ]] || { printf 'فایل ضروری پیدا نشد: %s\n' "$file" >&2; exit 1; }
done
printf 'در حال اجرای نصب اصلی…\n'
bash "$src/install.sh" "${args[@]}"
