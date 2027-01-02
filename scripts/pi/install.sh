#!/usr/bin/env bash
# Runs on the Raspberry Pi as root, from the folder scripts/pi.sh copied over.
#   /opt/promptanary      the game, the scoring model and Python packages
#   /var/lib/promptanary  pictures and the Pi's own host key
#   /etc/promptanary      the tunnel's credentials
set -euo pipefail
host="$1" root=/opt/promptanary data=/var/lib/promptanary etc=/etc/promptanary

# These come from Debian because PyPI has no 32-bit ARM builds of some of them.
packages=(python3-venv python3-numpy python3-pil python3-rapidfuzz python3-onnxruntime curl)
missing=()
for p in "${packages[@]}"; do dpkg-query -W -f '${Status}' "$p" 2>/dev/null | grep -q 'ok installed' || missing+=("$p"); done
[ ${#missing[@]} -eq 0 ] || DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends --no-upgrade --no-remove "${missing[@]}"

# Its own user, so a page on the internet can't reach anything else on this machine.
id promptanary >/dev/null 2>&1 || useradd --system --home-dir "$data" --shell /usr/sbin/nologin promptanary
mkdir -p "$root" "$etc"
install -d -m 750 -o promptanary -g promptanary "$data"

[ -x "$root/venv/bin/python" ] || python3 -m venv --system-site-packages "$root/venv"
if ! cmp -s constraints.txt "$root/constraints.txt"; then
  echo "Installing Python packages..."
  "$root/venv/bin/pip" install --quiet --disable-pip-version-check --only-binary :all: --extra-index-url https://www.piwheels.org/simple \
    -c constraints.txt fastapi uvicorn websockets httpx segno tokenizers
  cp constraints.txt "$root/constraints.txt"
fi

if [ -f tunnel.json ]; then
  install -m 640 -o root -g promptanary tunnel.json "$etc/tunnel.json"
  echo "TUNNEL=$(grep -oE '[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}' tunnel.json | head -1)" > "$etc/tunnel.env"
fi

rm -rf "$root/new" && mkdir "$root/new"
cp -r app "$root/new/app" && cp -r scorer "$root/new/scorer" && cp -r deck "$root/new/deck"
chown -R root:root "$root/new" && chmod -R u=rwX,go=rX "$root/new"
"$root/venv/bin/python" -m compileall -q "$root/new/app/promptanary"

tunnel_changed=""
if [ -f tunnel.json ] || ! cmp -s promptanary-tunnel.service /etc/systemd/system/promptanary-tunnel.service; then tunnel_changed=1; fi
cp promptanary.service promptanary-tunnel.service /etc/systemd/system/
systemctl daemon-reload
systemctl stop promptanary 2>/dev/null || true
rm -rf "$root/old"
[ ! -d "$root/current" ] || mv "$root/current" "$root/old"
mv "$root/new" "$root/current"

# Pictures are replaced as a set. The host key stays.
use_deck() {
  rm -rf "$data/images" "$data/stages"
  cp -r "$root/current/deck/." "$data/"
  printf %s "https://$host" > "$data/public-url"
  chown -R promptanary:promptanary "$data"
}
healthy() { for _ in $(seq 60); do curl -sf -m 2 http://127.0.0.1:8010/api/health >/dev/null && return 0; sleep 1; done; return 1; }

use_deck
systemctl enable --quiet promptanary promptanary-tunnel
systemctl start promptanary
if ! healthy; then
  echo "The new version didn't start:"; journalctl -u promptanary -n 25 --no-pager
  if [ -d "$root/old" ]; then
    echo "Going back to the last one."
    systemctl stop promptanary; rm -rf "$root/current"; mv "$root/old" "$root/current"; use_deck; systemctl start promptanary
  fi
  exit 1
fi
[ -z "$tunnel_changed" ] || systemctl stop promptanary-tunnel
since="$(date '+%F %T')"
if ! systemctl is-active --quiet promptanary-tunnel; then
  systemctl start promptanary-tunnel
  for _ in $(seq 60); do journalctl -u promptanary-tunnel --since "$since" --no-pager | grep -q "Registered tunnel connection" && exit 0; sleep 1; done
  echo "The game runs, but its tunnel hasn't connected yet. It keeps trying: journalctl -u promptanary-tunnel"
fi
