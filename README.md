# Cert Flashcard Trainer

Spaced-repetition flashcards for cert study (built for Andrew's CompTIA
Network+ prep alongside Professor Messer, works for any cert). Mobile-first,
stdlib-only Python, data persisted on the NUC in `data.json`.

- **Live (tailnet only):** https://nucwol3-ssd.taile72a68.ts.net:8486/
  (Tailscale Serve HTTPS 8486 → `127.0.0.1:8126`)
- **Version:** see `VERSION` (1.1.1)

## Features
- Decks: create / rename / delete; cards: add / edit / delete
- Import/export JSON + CSV (`front,back,tags`)
- Study sessions: tap-to-flip, Again / Good / Easy grading
- SM-2-lite scheduling: Again re-queues today and lowers ease; Good goes
  1d → 3d → interval×ease; Easy starts at 4d and raises ease
- Weak-topic review (sorted by lapses + accuracy, grouped by tag)
- Stats: due today, day streak, accuracy, reviewed today
- Seeded with one original Network+ fundamentals deck (24 cards:
  ports/protocols/OSI/addressing) — edit or delete freely
- No wake lock / fullscreen of its own: the Service Launcher master
  Awake toggle covers embedded use; embedded phone view clears the
  launcher overlay

## Run / restart (NUC)
```sh
sudo rc-service cert-flashcard-trainer restart   # OpenRC, enabled at boot
# or manually:
cd ~/cert-flashcard-trainer && python3 server.py   # 127.0.0.1:8126
tailscale serve --bg --https=8486 http://127.0.0.1:8126
```

## Offline / if it's down
1. Check the NUC is awake and on the tailnet (`tailscale status`).
2. `sudo rc-service cert-flashcard-trainer status`, then `restart`.
3. Logs: `~/cert-flashcard-trainer/server.log` / `server-error.log`.
4. Health: `curl http://127.0.0.1:8126/healthz` on the NUC.
5. Your cards/progress live in `~/cert-flashcard-trainer/data.json` —
   back it up by copying that file; export decks from the Cards tab too.
   There is no offline phone copy; without the NUC/tailnet it won't load.

## Tests
```sh
python3 -m unittest test_trainer -v
```
- v1.0.2 (Dec 15, 2026): page is its own momentum scroll container (`overflow-y:auto` + `-webkit-overflow-scrolling:touch` + `overscroll-behavior:contain`), so it scrolls inside the Service Launcher's fixed viewer frame on iOS (same fix as Subscription Tracker v1.0.1).
- v1.1.0 (Dec 27, 2026): Aero app-ification — no in-app name/tagline
  header (the shell names the app; small version chip in the side nav),
  auto light/dark, desktop side nav (Study/Decks/Cards) with full-width
  grids (study + weak topics side by side, deck cards auto-fill, card
  form + list side by side, flashcard scales with the window); phone
  keeps the bottom tab bar and single column. Decks/progress untouched.
- v1.1.1 (Dec 27, 2026): study area fills the desktop window height
  with an empty-state prompt before a session starts.
