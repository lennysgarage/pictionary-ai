# Promptanary

A party game. An AI painted something, the picture sharpens, and everyone guesses the prompt. Play on phones around a TV, on computers, or by yourself.

## Game night

```bash
./party.sh
```

It prints a TV link and a deck link, and guests scan the QR code on the TV. The site goes out through a Cloudflare tunnel, so guests don't need your Wi-Fi. Use `./party.sh --local` to stay on this computer.

- Keep the computer awake, and don't run another model on the GPU.
- New to the game? "How to play" on the TV plays a 30-second demo for the room. On a phone it opens a practice round with real scores.
- On the TV: `F` for full screen, space to pause, `→` to skip, `M` to turn the music on or off. In a lobby the TV opened, the first person to join can also start, pause and skip from their phone.
- The TV plays music in the lobby and during the game. The speaker button turns it off, and that screen remembers it. Browsers stay silent until someone clicks or presses a key on the page. Phones don't play any. To use other songs, change the mp3s in `frontend/src/music`. The ones there are by Kevin MacLeod, listed in `frontend/src/music/CREDITS.md`.
- Phones that lock or lose signal rejoin with their score. If someone switches browsers, they get their seat back by typing the same name.
- Click the address on the TV to copy the link.
- "Play again" keeps everyone in the same lobby. "New lobby" closes it and opens one with a new code.
- Pictures you've played go to the back of the line, even after a restart. To start fresh after test games, press "Reset" on the deck page or run `uv run python scripts/reset_played.py`.
- To host from another device, open the second TV link that `./party.sh` prints there. The game still runs on this computer.
- Logs are in `data/logs`.

### Lobbies

Anyone who opens the site can do three things while the game is running:

- **Create a lobby.** Whoever creates it is the host and plays too, on a phone or a computer. They get the code to share, the settings and the Start button, and can tap a player to remove them. If the host leaves, or is disconnected for a minute, the next player can run the game.
- **Play solo.** Five rounds start right away. Nobody else can join until the player presses "Invite friends" at the end, which turns it into a normal lobby. Solo only uses the general deck, even in the host's browser, so it doesn't use up your own pictures.
- **Use this screen as the TV** (`/tv`). Type a lobby's code to show it there, before or during a game. A TV like that only shows the game, and the host keeps the controls. "Show on a TV" in the lobby opens the same thing in a second window. A lobby opened on the TV itself is run from the TV, which is what the link from `./party.sh` does.

Without a TV, the scores and the best and worst guesses show up on the players' own screens.

What a lobby can play depends on the host key:

- **Without the host key**, a lobby only plays the general deck. Your own prompts, photos and guest pictures stay out, and there are no bonus rounds, so nobody else can use your GPU.
- **With the host key**, it plays everything. The TV link has the key in it, and that browser remembers it for the address you opened. To create full lobbies from another device, open `/tv?key=...` there once.
- Whoever opens a lobby can only run that one. The deck page always needs the host key.
- Up to 20 lobbies without the key can be open at once. They close about 30 minutes after everyone leaves, or after a minute if nobody joined. When all the slots are taken, one that everyone left makes way after 3 minutes, or one that's sitting idle after 30. Solo games have their own slots, twice as many, and close 3 minutes after the player leaves.
- After 30 wrong codes in 10 minutes, a network has to wait before trying more. People already in a lobby aren't affected. The limits are at the top of `promptanary/app.py`.

## How it plays

- 10 rounds of 45 seconds, everyone for themselves, plus one bonus round. Whoever runs the lobby can change all of that, and set up teams of 2, 3 or 4.
- To play only the pictures you added yourself, set **Pictures** to **Only ours** in the lobby. It needs a lobby opened with the host key. Bonus rounds have their own setting, and a game with fewer pictures than rounds is just shorter.
- Pictures start blocky and are fully sharp a little before halfway. To change that, edit `STAGES` in `promptanary/library.py` (widths in pixels) and `SHARP_BY` in `promptanary/game.py`.
- With teams on, anyone can rename their team in the lobby, and shuffling the teams resets the names.
- Your best guess in each round counts, or your team's, up to 1,000 points. Early guesses are worth more.
- Before the game, guests can write a prompt for the bonus round. Whoever wrote it sits that round out, along with their team, and earns the average of what everyone else scores. It pays double.

## The deck

Only approved pictures are played. On the deck page you can approve, repaint or leave out each one, and add your own prompts. You can also add a photo of your friends and say what to change in it. Choose a file, drag a photo in from a folder or another tab such as Google Photos, or paste a copied image. The caption is what people guess, and the change is what the model does, so spell it out: "the boys playing mahjong" and "Replace the poker table and chips with a mahjong table covered in tiles". Leave the change empty to play the picture as it is, for example one you made with another image model. You can edit both later, and saving a new caption doesn't repaint the picture. Pictures guests asked for are kept under "Guest pictures", where you can add them to the deck. Ones that haven't been played stay covered, so they don't spoil the bonus round for you. Your prompts and all pictures stay in `data/`, which git ignores. The general prompts are in `decks/general.json`.

## Set up a new machine

You need an NVIDIA GPU with 12 GB, [uv](https://docs.astral.sh/uv/), Node 22 or later, and `cloudflared`.

```bash
uv sync
./scripts/get-models.sh   # about 16 GB
```

### A permanent address

Without this, guests get a temporary address that changes every time you start the game. If you have a domain on Cloudflare, run this once and approve it in the browser:

```bash
./scripts/setup-tunnel.sh party.example.com
```

From then on `./party.sh` uses that address. It only works while the game is running. The tunnel's credentials stay in `data/`, and deleting `data/hostname` goes back to temporary links.

### Always on, on a Raspberry Pi

The game can also run on a Raspberry Pi, so people can play any time without your PC. It has its own address, and it only gets the approved general pictures. Your prompts, photos and guest pictures never leave your PC, and there's no painting or bonus round there.

```bash
./scripts/pi.sh pi@192.168.1.20 play.example.com
```

Run the same command again after changing the game or approving more general pictures. It takes about a minute, closes any lobbies that are open on the Pi, and goes back to the last version if the new one doesn't start.

- The Pi needs a system based on Debian 13, `cloudflared`, and sudo without a password.
- The first run gives the Pi its own Cloudflare tunnel, then prints the command that points the address at it.
- The game runs as its own user, which can't read anyone's home folder. Check on it with `sudo journalctl -u promptanary`.
- It's set to 4 lobbies of 12, plus 8 solo games, in `scripts/pi/promptanary.service`. On a Pi 2, 24 players in 3 lobbies got their scores in about 0.2 seconds. With 64 players, pictures took up to 6 seconds.
- Codes only work at the address they came from. A party on your PC has its own address, which is the one in the QR code.

## How it's built

| Part | What it does |
|---|---|
| `promptanary/game.py` | One room: teams, rounds, scoring, and what each screen may see |
| `promptanary/app.py` | Web pages, websockets, and the host key check |
| `promptanary/scoring.py` | Scores a guess from meaning (all-MiniLM-L6-v2 on ONNX Runtime, on the CPU) and matching words, with typo repair |
| `promptanary/imaging.py` | FLUX.2 [klein] 4B, in its own process so a GPU crash can't end the game |
| `frontend/src/Tutorial.tsx` | The practice round and the TV demo. Their picture isn't in the deck |
| `promptanary/library.py` | Prompts, approvals and pictures |
| `scripts/pi/` | What the Raspberry Pi installs and runs |
| `frontend/` | React pages for players, the TV and the deck |

```bash
uv run pytest                                              # tests
uv run python scripts/simulate.py --players 30             # fake guests, some with bad signal
cd frontend && npm run dev                                 # live-reloading site on top of a running game server
```
