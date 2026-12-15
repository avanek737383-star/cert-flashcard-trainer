#!/usr/bin/env python3
"""Cert Flashcard Trainer — spaced-repetition flashcards on the NUC tailnet.

Stdlib only. Data persists in data.json next to this file (gitignored).
Tailnet HTTPS 8486 -> 127.0.0.1:8126 via `tailscale serve`.
"""
import csv
import io
import json
import os
import threading
import uuid
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8126"))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.environ.get("DATA_FILE", os.path.join(BASE_DIR, "data.json"))
LOCK = threading.Lock()

try:
    VERSION = open(os.path.join(BASE_DIR, "VERSION")).read().strip()
except OSError:
    VERSION = "1.0.0"

# Original starter cards written for Andrew (factual Network+ fundamentals).
SEED_CARDS = [
    ("Which port does SSH use by default?", "TCP 22", "ports"),
    ("Which port does DNS use, and which transport is typical for queries?", "Port 53; UDP for most queries, TCP for zone transfers and large responses.", "ports"),
    ("Which ports do HTTP and HTTPS use?", "HTTP: TCP 80. HTTPS: TCP 443.", "ports"),
    ("Which ports does DHCP use?", "UDP 67 (server) and UDP 68 (client).", "ports"),
    ("Which port does SMTP use for mail submission from a client?", "TCP 587 (submission, usually with STARTTLS). Server-to-server relay is TCP 25.", "ports"),
    ("Which ports do POP3 and IMAP use (secure variants)?", "POP3S: TCP 995. IMAPS: TCP 993. (Plain: 110 and 143.)", "ports"),
    ("Which port does RDP use?", "TCP/UDP 3389.", "ports"),
    ("Which port does SMB use?", "TCP 445.", "ports"),
    ("Which port does LDAP use, and its secure variant?", "LDAP: TCP/UDP 389. LDAPS: TCP 636.", "ports"),
    ("Which ports do SNMP agents and traps use?", "UDP 161 for polling agents, UDP 162 for traps.", "ports"),
    ("Which port does NTP use?", "UDP 123.", "ports"),
    ("Which port does FTP use for control, and what about data?", "Control: TCP 21. Active-mode data: TCP 20; passive mode uses ephemeral ports.", "ports"),
    ("Name the 7 OSI layers from bottom to top.", "1 Physical, 2 Data Link, 3 Network, 4 Transport, 5 Session, 6 Presentation, 7 Application.", "osi"),
    ("At which OSI layer do switches primarily operate, and what address do they use?", "Layer 2 (Data Link); MAC addresses.", "osi"),
    ("At which OSI layer do routers operate, and what address do they use?", "Layer 3 (Network); IP addresses.", "osi"),
    ("TCP vs UDP: which is connection-oriented and guarantees delivery?", "TCP — handshakes, sequencing, acknowledgments, retransmission. UDP is connectionless and best-effort.", "protocols"),
    ("What are the three steps of the TCP handshake?", "SYN, SYN-ACK, ACK.", "protocols"),
    ("What does ARP do?", "Maps an IPv4 address to a MAC address on the local network (broadcast request, unicast reply).", "protocols"),
    ("What is the APIPA/link-local IPv4 range, and what does seeing it usually mean?", "169.254.0.0/16 — the device couldn't reach a DHCP server and self-assigned an address.", "addressing"),
    ("How many usable host addresses in a /24? A /26?", "/24: 254 usable (256 minus network + broadcast). /26: 62 usable.", "addressing"),
    ("What is the default subnet mask for a /26?", "255.255.255.192.", "addressing"),
    ("What does NAT/PAT do at a home router?", "Translates many private LAN addresses to one public address, distinguishing sessions by port numbers (PAT/NAPT).", "addressing"),
    ("Which Wi-Fi standards map to 802.11ac and 802.11ax?", "802.11ac = Wi-Fi 5 (5 GHz). 802.11ax = Wi-Fi 6/6E (2.4/5 GHz, plus 6 GHz for 6E).", "wireless"),
    ("What is a VLAN for?", "Logically segments one physical switch/network into separate broadcast domains; traffic between VLANs needs a router or Layer 3 switch.", "switching"),
]


def today():
    return date.today()


def new_card(deck_id, front, back, tags=""):
    return {
        "id": uuid.uuid4().hex[:12], "deck_id": deck_id,
        "front": front.strip(), "back": back.strip(), "tags": tags.strip(),
        "ease": 2.5, "interval": 0, "reps": 0, "lapses": 0,
        "due": today().isoformat(), "reviews": 0, "correct": 0,
    }


def seed_data():
    deck_id = "network-plus-starter"
    return {
        "decks": [{"id": deck_id, "name": "Network+ Fundamentals (starter)",
                   "desc": "Original ports / protocols / OSI basics. Edit freely — it's yours."}],
        "cards": [new_card(deck_id, f, b, t) for f, b, t in SEED_CARDS],
        "log": [],  # {date, card_id, grade}
    }


def load():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE) as f:
            return json.load(f)
    data = seed_data()
    save(data)
    return data


def save(data):
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, DATA_FILE)


def grade_card(card, grade, on=None):
    """SM-2-lite. Returns the mutated card."""
    on = on or today()
    card["reviews"] = card.get("reviews", 0) + 1
    if grade == "again":
        card["lapses"] = card.get("lapses", 0) + 1
        card["reps"] = 0
        card["interval"] = 0
        card["ease"] = max(1.3, round(card.get("ease", 2.5) - 0.2, 2))
        card["due"] = on.isoformat()  # stays due today; re-queued in session
    elif grade in ("good", "easy"):
        card["correct"] = card.get("correct", 0) + 1
        reps = card.get("reps", 0)
        if grade == "easy":
            card["ease"] = round(card.get("ease", 2.5) + 0.15, 2)
            interval = 4 if reps == 0 else max(2, round(card["interval"] * card["ease"] * 1.3))
        else:
            interval = 1 if reps == 0 else 3 if reps == 1 else max(2, round(card["interval"] * card["ease"]))
        card["reps"] = reps + 1
        card["interval"] = interval
        card["due"] = (on + timedelta(days=interval)).isoformat()
    else:
        raise ValueError("grade must be again, good, or easy")
    return card


def compute_stats(data, on=None):
    on = on or today()
    due = [c for c in data["cards"] if c["due"] <= on.isoformat()]
    log = data.get("log", [])
    total = len(log)
    correct = sum(1 for e in log if e["grade"] in ("good", "easy"))
    days = sorted({e["date"] for e in log}, reverse=True)
    streak = 0
    cursor = on
    if days and days[0] != on.isoformat():  # allow streak ending yesterday
        cursor = on - timedelta(days=1)
    day_set = set(days)
    while cursor.isoformat() in day_set:
        streak += 1
        cursor -= timedelta(days=1)
    topics = {}
    for c in data["cards"]:
        for tag in [t.strip() for t in c.get("tags", "").split(",") if t.strip()] or ["untagged"]:
            t = topics.setdefault(tag, {"tag": tag, "cards": 0, "reviews": 0, "correct": 0, "lapses": 0})
            t["cards"] += 1
            t["reviews"] += c.get("reviews", 0)
            t["correct"] += c.get("correct", 0)
            t["lapses"] += c.get("lapses", 0)
    weak = sorted(topics.values(),
                  key=lambda t: ((t["correct"] / t["reviews"]) if t["reviews"] else 1.0, -t["lapses"]))
    for t in weak:
        t["accuracy"] = round(100 * t["correct"] / t["reviews"]) if t["reviews"] else None
    return {
        "due_today": len(due), "total_cards": len(data["cards"]),
        "reviews_total": total,
        "accuracy": round(100 * correct / total) if total else None,
        "streak_days": streak,
        "reviewed_today": sum(1 for e in log if e["date"] == on.isoformat()),
        "weak_topics": weak,
    }


def parse_import(fmt, content):
    """Return list of {front, back, tags}. Raises ValueError on bad input."""
    rows = []
    if fmt == "json":
        parsed = json.loads(content)
        items = parsed.get("cards", parsed) if isinstance(parsed, dict) else parsed
        if not isinstance(items, list):
            raise ValueError("JSON must be a list of cards or {\"cards\": [...]}")
        for it in items:
            rows.append({"front": str(it.get("front", "")), "back": str(it.get("back", "")),
                         "tags": str(it.get("tags", ""))})
    elif fmt == "csv":
        reader = csv.DictReader(io.StringIO(content))
        if not reader.fieldnames or "front" not in [h.strip().lower() for h in reader.fieldnames]:
            # headerless: front,back,tags
            for row in csv.reader(io.StringIO(content)):
                if len(row) >= 2:
                    rows.append({"front": row[0], "back": row[1],
                                 "tags": row[2] if len(row) > 2 else ""})
        else:
            for row in reader:
                low = {k.strip().lower(): (v or "") for k, v in row.items() if k}
                rows.append({"front": low.get("front", ""), "back": low.get("back", ""),
                             "tags": low.get("tags", "")})
    else:
        raise ValueError("format must be json or csv")
    rows = [r for r in rows if r["front"].strip() and r["back"].strip()]
    if not rows:
        raise ValueError("no valid cards found (need front + back)")
    return rows


ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
<rect width="128" height="128" rx="28" fill="#0b1220"/>
<rect x="22" y="34" width="84" height="60" rx="10" fill="#1e3a5f" transform="rotate(-6 64 64)"/>
<rect x="22" y="34" width="84" height="60" rx="10" fill="#38bdf8" transform="rotate(4 64 64)"/>
<text x="64" y="78" font-size="40" text-anchor="middle" fill="#0b1220" font-family="sans-serif" font-weight="bold">?</text>
</svg>"""

MANIFEST = {"name": "Cert Flashcard Trainer", "short_name": "Flashcards",
            "start_url": "/", "display": "standalone",
            "background_color": "#0b1220", "theme_color": "#0b1220",
            "icons": [{"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml"}]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, ctype, data, extra=None):
        if isinstance(data, str):
            data = data.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, status=200):
        self._send(status, "application/json", json.dumps(obj))

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        return json.loads(raw or b"{}")

    def do_GET(self):
        u = urlparse(self.path)
        path, qs = u.path, parse_qs(u.query)
        if path in ("/", "/index.html"):
            with open(os.path.join(BASE_DIR, "index.html"), "rb") as f:
                self._send(200, "text/html; charset=utf-8", f.read())
        elif path == "/healthz":
            self._json({"ok": True, "service": "cert-flashcard-trainer",
                        "version": VERSION, "port": PORT})
        elif path == "/icon.svg":
            self._send(200, "image/svg+xml", ICON_SVG)
        elif path == "/manifest.webmanifest":
            self._json(MANIFEST)
        elif path == "/api/state":
            with LOCK:
                data = load()
            self._json({"version": VERSION, "decks": data["decks"],
                        "cards": data["cards"], "stats": compute_stats(data)})
        elif path == "/api/export":
            deck_id = (qs.get("deck_id") or [""])[0]
            fmt = (qs.get("format") or ["json"])[0]
            with LOCK:
                data = load()
            cards = [c for c in data["cards"] if not deck_id or c["deck_id"] == deck_id]
            deck = next((d for d in data["decks"] if d["id"] == deck_id), None)
            name = (deck["name"] if deck else "all-decks").replace(" ", "-").lower()
            slim = [{"front": c["front"], "back": c["back"], "tags": c["tags"]} for c in cards]
            if fmt == "csv":
                buf = io.StringIO()
                w = csv.DictWriter(buf, fieldnames=["front", "back", "tags"])
                w.writeheader(); w.writerows(slim)
                self._send(200, "text/csv", buf.getvalue(),
                           {"Content-Disposition": f'attachment; filename="{name}.csv"'})
            else:
                self._send(200, "application/json",
                           json.dumps({"deck": deck["name"] if deck else "All decks",
                                       "cards": slim}, indent=1),
                           {"Content-Disposition": f'attachment; filename="{name}.json"'})
        else:
            self._send(404, "text/plain", "Not Found")

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            body = self._body()
            with LOCK:
                data = load()
                if path == "/api/decks":
                    name = str(body.get("name", "")).strip()
                    if not name:
                        raise ValueError("deck name required")
                    deck = {"id": uuid.uuid4().hex[:12], "name": name,
                            "desc": str(body.get("desc", "")).strip()}
                    data["decks"].append(deck)
                elif path == "/api/cards":
                    if not any(d["id"] == body.get("deck_id") for d in data["decks"]):
                        raise ValueError("unknown deck")
                    if not str(body.get("front", "")).strip() or not str(body.get("back", "")).strip():
                        raise ValueError("front and back required")
                    data["cards"].append(new_card(body["deck_id"], str(body["front"]),
                                                  str(body["back"]), str(body.get("tags", ""))))
                elif path == "/api/review":
                    card = next((c for c in data["cards"] if c["id"] == body.get("card_id")), None)
                    if not card:
                        raise ValueError("unknown card")
                    grade_card(card, str(body.get("grade", "")))
                    data.setdefault("log", []).append(
                        {"date": today().isoformat(), "card_id": card["id"],
                         "grade": body["grade"]})
                elif path == "/api/import":
                    rows = parse_import(str(body.get("format", "")), str(body.get("content", "")))
                    deck_id = body.get("deck_id")
                    if not deck_id or not any(d["id"] == deck_id for d in data["decks"]):
                        deck = {"id": uuid.uuid4().hex[:12],
                                "name": str(body.get("deck_name") or "Imported deck").strip(),
                                "desc": "Imported " + today().isoformat()}
                        data["decks"].append(deck)
                        deck_id = deck["id"]
                    data["cards"].extend(new_card(deck_id, r["front"], r["back"], r["tags"])
                                         for r in rows)
                else:
                    self._send(404, "text/plain", "Not Found")
                    return
                save(data)
            self._json({"ok": True, "decks": data["decks"], "cards": data["cards"],
                        "stats": compute_stats(data)})
        except (ValueError, json.JSONDecodeError) as e:
            self._json({"ok": False, "error": str(e)}, 400)

    def do_PUT(self):
        path = urlparse(self.path).path
        try:
            body = self._body()
            with LOCK:
                data = load()
                if path.startswith("/api/decks/"):
                    deck = next((d for d in data["decks"] if d["id"] == path.rsplit("/", 1)[1]), None)
                    if not deck:
                        raise ValueError("unknown deck")
                    deck["name"] = str(body.get("name", deck["name"])).strip() or deck["name"]
                    deck["desc"] = str(body.get("desc", deck["desc"])).strip()
                elif path.startswith("/api/cards/"):
                    card = next((c for c in data["cards"] if c["id"] == path.rsplit("/", 1)[1]), None)
                    if not card:
                        raise ValueError("unknown card")
                    for k in ("front", "back", "tags"):
                        if k in body:
                            card[k] = str(body[k]).strip()
                    if not card["front"] or not card["back"]:
                        raise ValueError("front and back required")
                else:
                    self._send(404, "text/plain", "Not Found")
                    return
                save(data)
            self._json({"ok": True, "decks": data["decks"], "cards": data["cards"],
                        "stats": compute_stats(data)})
        except (ValueError, json.JSONDecodeError) as e:
            self._json({"ok": False, "error": str(e)}, 400)

    def do_DELETE(self):
        path = urlparse(self.path).path
        with LOCK:
            data = load()
            if path.startswith("/api/decks/"):
                did = path.rsplit("/", 1)[1]
                data["decks"] = [d for d in data["decks"] if d["id"] != did]
                data["cards"] = [c for c in data["cards"] if c["deck_id"] != did]
            elif path.startswith("/api/cards/"):
                cid = path.rsplit("/", 1)[1]
                data["cards"] = [c for c in data["cards"] if c["id"] != cid]
            else:
                self._send(404, "text/plain", "Not Found")
                return
            save(data)
        self._json({"ok": True, "decks": data["decks"], "cards": data["cards"],
                    "stats": compute_stats(data)})


if __name__ == "__main__":
    print(f"Cert Flashcard Trainer v{VERSION} on http://{HOST}:{PORT}", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
