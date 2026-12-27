#!/usr/bin/env bash
# Puts the game on a Raspberry Pi, where it's always on with the general pictures only.
# Run it again after changing the game or approving more general pictures.
#   ./scripts/pi.sh pi@192.168.1.20 play.example.com
# The Pi needs Debian 13 (or Raspberry Pi OS / DietPi based on it), cloudflared, and sudo without a password.
set -euo pipefail
cd "$(dirname "$0")/.."
pi="${1:?Say which computer, like pi@192.168.1.20}" host="${2:?Say which address to use, like play.example.com}"
[[ "$host" =~ ^[a-z0-9.-]+$ ]] || { echo "That address doesn't look right: $host"; exit 1; }
out="$(mktemp -d)"; trap 'rm -rf "$out"' EXIT

echo "Building the site..."
[ -d frontend/node_modules ] || (cd frontend && npm ci)
(cd frontend && npx tsc -b && npx vite build --outDir "$out/app/frontend/dist" --emptyOutDir --logLevel warn)
mkdir -p "$out/app/promptanary"
cp promptanary/*.py "$out/app/promptanary/"
cp -r decks "$out/app/decks"
cp scripts/pi/install.sh scripts/pi/*.service "$out/"
./scripts/get-scorer.sh models/pi model_qint8_arm64.onnx
cp -r models/pi "$out/scorer"
uv run --frozen --no-sync python scripts/pi/export_deck.py "$out/deck"
uv export --frozen --no-default-groups --no-hashes --no-annotate --no-header --quiet -o "$out/constraints.txt" >/dev/null

echo "Copying to the Pi..."
tar -C "$out" -czf - . | ssh "$pi" 'rm -rf ~/promptanary-new && mkdir ~/promptanary-new && tar -C ~/promptanary-new -xzf -'

# The Pi gets its own tunnel. Its credentials go straight there and aren't kept here.
if ! ssh -n "$pi" 'sudo -n test -f /etc/promptanary/tunnel.json'; then
  [ -f ~/.cloudflared/cert.pem ] || cloudflared tunnel login
  (umask 077; cloudflared tunnel create --credentials-file "$out/tunnel.json" promptanary-pi)
  ssh "$pi" 'umask 077; cat > ~/promptanary-new/tunnel.json' < "$out/tunnel.json"
fi

ssh -n "$pi" "cd ~/promptanary-new && sudo -n bash install.sh $host; code=\$?; cd ~ && rm -rf ~/promptanary-new; exit \$code"
echo "The game is running on the Pi."
id="$(ssh -n "$pi" "sudo -n sed -nE 's/^TUNNEL=//p' /etc/promptanary/tunnel.env")"
echo "If $host doesn't point at the Pi yet, run:"
echo "  cloudflared tunnel route dns $id $host"
