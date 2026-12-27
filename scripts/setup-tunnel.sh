#!/usr/bin/env bash
# One time only: gives the game a permanent address on a domain you have on Cloudflare.
#   ./scripts/setup-tunnel.sh party.example.com
# After this, ./party.sh uses it every time. To go back to temporary links, delete data/hostname.
set -euo pipefail
cd "$(dirname "$0")/.."
host="${1:?Say which address to use, like party.example.com}"
umask 077
mkdir -p data

# Opens a Cloudflare page. Pick the domain the address belongs to and press Authorize.
[ -f ~/.cloudflared/cert.pem ] || cloudflared tunnel login

[ -f data/tunnel.json ] || cloudflared tunnel create --credentials-file "$PWD/data/tunnel.json" promptanary
id="$(grep -oE '[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}' data/tunnel.json | head -1)"

# Never replaces a DNS record that's already there: this stops with an error instead.
routed="$(cloudflared tunnel route dns "$id" "$host" 2>&1)" || { echo "$routed"; exit 1; }
echo "$routed"
# If a different domain was authorized, Cloudflare adds it to the end of the name.
if ! grep -qE "(^| )${host//./\\.}( |\$)" <<<"$routed"; then
  echo "That made the wrong address. Delete that DNS record and ~/.cloudflared/cert.pem, then run this again and pick the domain in $host."
  exit 1
fi
echo "$host" > data/hostname
echo "Done. ./party.sh will use https://$host from now on."
