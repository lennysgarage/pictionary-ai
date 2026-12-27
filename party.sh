#!/usr/bin/env bash
# Starts everything for a game night and prints the links. Ctrl+C stops it all.
#   ./party.sh           with a public link, so guests don't need your Wi-Fi
#   ./party.sh --local   this computer only
set -euo pipefail
cd "$(dirname "$0")"

port="${PROMPTANARY_PORT:-8010}"
image_port="${PROMPTANARY_IMAGE_PORT:-8011}"
logs=data/logs
mkdir -p "$logs"
export HF_HUB_OFFLINE=1  # everything needed was downloaded by scripts/get-models.sh
pids=()
stop() { trap - EXIT INT TERM; echo; echo "Stopping."; kill "${pids[@]}" 2>/dev/null || true; wait 2>/dev/null || true; }
trap stop EXIT INT TERM

for p in "$port" "$image_port"; do
  if (exec 3<>"/dev/tcp/127.0.0.1/$p") 2>/dev/null; then echo "Port $p is already in use. Is the game already running?"; trap - EXIT; exit 1; fi
done
rm -f data/public-url  # last time's address may be dead
[ -d frontend/node_modules ] || (cd frontend && npm ci)
if [ ! -f frontend/dist/index.html ] || [ -n "$(find frontend/src frontend/index.html -newer frontend/dist/index.html -print -quit)" ]; then
  echo "Building the site..."; (cd frontend && npm run build >/dev/null)
fi

# If a process dies mid-party, start it again.
keep_alive() { local log=$1; shift; while true; do "$@" >>"$log" 2>&1 & child=$!; trap 'kill $child 2>/dev/null; exit 0' TERM INT; wait $child || true; echo "$(date +%T) restarted" >>"$log"; sleep 1; done; }

keep_alive "$logs/images.log" .venv/bin/uvicorn promptanary.imaging:app --port "$image_port" --no-access-log & pids+=($!)
keep_alive "$logs/game.log" .venv/bin/uvicorn promptanary.app:app --port "$port" --no-access-log \
  --ws-ping-interval 15 --ws-ping-timeout 20 --proxy-headers --forwarded-allow-ips 127.0.0.1 & pids+=($!)

printf 'Starting the game'
for _ in $(seq 90); do curl -sf "http://127.0.0.1:$port/api/health" >/dev/null && break; printf .; sleep 1; done
curl -sf "http://127.0.0.1:$port/api/health" >/dev/null || { echo; echo "The game didn't start:"; tail -20 "$logs/game.log"; exit 1; }
key="$(cat data/host.key)"

public=""
share() { curl -sf -X PUT "http://127.0.0.1:$port/api/public-url" -H "X-Host-Key: $key" -H 'Content-Type: application/json' -d "{\"url\":\"$1\"}" >/dev/null; }
: >"$logs/tunnel.log"
if [ "${1:-}" = "--local" ]; then
  :
elif [ -f data/hostname ] && [ -f data/tunnel.json ]; then  # the permanent address from scripts/setup-tunnel.sh
  id="$(grep -oE '[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}' data/tunnel.json | head -1)"
  keep_alive "$logs/tunnel.log" cloudflared tunnel --no-autoupdate run --credentials-file data/tunnel.json --url "http://127.0.0.1:$port" "$id" & pids+=($!)
  public="https://$(cat data/hostname)"
  share "$public"
  for _ in $(seq 30); do grep -q 'Registered tunnel connection' "$logs/tunnel.log" && break; printf .; sleep 1; done
  grep -q 'Registered tunnel connection' "$logs/tunnel.log" || { echo; echo "The tunnel hasn't connected yet, so guests can't join. It keeps trying. See $logs/tunnel.log"; }
else
  cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:$port" >>"$logs/tunnel.log" 2>&1 & pids+=($!)
  for _ in $(seq 40); do
    public="$(grep -om1 'https://[a-z0-9-]*\.trycloudflare\.com' "$logs/tunnel.log" || true)"
    [ -n "$public" ] && break; printf .; sleep 1
  done
  if [ -n "$public" ]; then
    # Ask a public DNS server until the address exists. Looking it up normally too early makes
    # this computer, or the home router, remember "not found" for a while.
    host="${public#https://}"
    for _ in $(seq 30); do
      curl -s -m 4 -H 'accept: application/dns-json' "https://1.1.1.1/dns-query?name=$host&type=A" | grep -q '"type":1,' && break
      printf .; sleep 1
    done
    share "$public"
  else
    echo; echo "No public link came back, so only this computer can join. See $logs/tunnel.log"
  fi
fi

cat <<EOF


  TV (open on this computer)   http://localhost:$port/tv?key=$key
  Deck (check the pictures)    http://localhost:$port/deck?key=$key
  Guests                       scan the code on the TV${public:+, or go to $public}
                               They can also create their own lobby there, with the general deck only.
${public:+
  Hosting from another device? Open these there instead:
  TV    $public/tv?key=$key
  Deck  $public/deck?key=$key
}
  Keep the key to yourself. The image model takes a minute to load.
  Ctrl+C stops everything.

EOF
wait
