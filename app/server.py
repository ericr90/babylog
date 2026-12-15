"""Babylog: kleine web-app om voedingen en luiers van de baby bij te houden.

Alleen Python-standaardbibliotheek: geen externe afhankelijkheden.
Data wordt opgeslagen in SQLite (standaard /data/babylog.db).
"""

import base64
import csv
import hmac
import io
import json
import os
import re
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

DB_PATH = os.environ.get("DB_PATH", "/data/babylog.db")
PORT = int(os.environ.get("PORT", "8080"))
BABY_NAME = os.environ.get("BABY_NAME", "Baby")
AUTH_USER = os.environ.get("AUTH_USER", "")
AUTH_PASSWORD = os.environ.get("AUTH_PASSWORD", "")
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
ROUTE_RE = re.compile(r"^/api/(feeds|diapers)(?:/(\d+))?$")

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}

_lock = threading.Lock()


def db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    with db() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS feeds (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                amount_ml INTEGER NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS diapers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                wet INTEGER NOT NULL DEFAULT 0,
                dirty INTEGER NOT NULL DEFAULT 0,
                temp_c REAL,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE INDEX IF NOT EXISTS idx_feeds_ts ON feeds(ts);
            CREATE INDEX IF NOT EXISTS idx_diapers_ts ON diapers(ts);
            """
        )
        # Migratie: kolom voor vitamine D toevoegen aan bestaande databases
        cols = [r[1] for r in conn.execute("PRAGMA table_info(feeds)")]
        if "vitamin_d" not in cols:
            conn.execute("ALTER TABLE feeds ADD COLUMN vitamin_d INTEGER NOT NULL DEFAULT 0")


class ValidationError(Exception):
    pass


def clean_feed(data):
    ts = str(data.get("ts", ""))
    if not TS_RE.match(ts):
        raise ValidationError("Ongeldige datum/tijd")
    try:
        amount = int(round(float(data.get("amount_ml"))))
    except (TypeError, ValueError):
        raise ValidationError("Ongeldige hoeveelheid")
    if not 0 <= amount <= 1000:
        raise ValidationError("Hoeveelheid moet tussen 0 en 1000 ml liggen")
    vitamin_d = 1 if data.get("vitamin_d") else 0
    note = str(data.get("note") or "")[:500]
    return {"ts": ts, "amount_ml": amount, "vitamin_d": vitamin_d, "note": note}


def clean_diaper(data):
    ts = str(data.get("ts", ""))
    if not TS_RE.match(ts):
        raise ValidationError("Ongeldige datum/tijd")
    wet = 1 if data.get("wet") else 0
    dirty = 1 if data.get("dirty") else 0
    temp = data.get("temp_c")
    if temp in (None, ""):
        temp = None
    else:
        try:
            temp = round(float(str(temp).replace(",", ".")), 1)
        except ValueError:
            raise ValidationError("Ongeldige temperatuur")
        if not 30.0 <= temp <= 45.0:
            raise ValidationError("Temperatuur moet tussen 30 en 45 °C liggen")
    if not wet and not dirty and temp is None:
        raise ValidationError("Kies 💧 en/of 💩, of vul een temperatuur in")
    note = str(data.get("note") or "")[:500]
    return {"ts": ts, "wet": wet, "dirty": dirty, "temp_c": temp, "note": note}


CLEANERS = {"feeds": clean_feed, "diapers": clean_diaper}
COLUMNS = {
    "feeds": ["ts", "amount_ml", "vitamin_d", "note"],
    "diapers": ["ts", "wet", "dirty", "temp_c", "note"],
}


class Handler(BaseHTTPRequestHandler):
    server_version = "Babylog/1.0"

    def log_message(self, fmt, *args):  # compacte logging
        print("%s %s" % (self.address_string(), fmt % args), flush=True)

    # ---------- helpers ----------
    def _authorized(self):
        if not AUTH_PASSWORD:
            return True
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            user, _, pw = base64.b64decode(header[6:]).decode("utf-8").partition(":")
        except Exception:
            return False
        return hmac.compare_digest(user, AUTH_USER or user) and hmac.compare_digest(pw, AUTH_PASSWORD)

    def _send(self, status, body=b"", ctype="application/json; charset=utf-8", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj).encode("utf-8"))

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 100_000:
            raise ValidationError("Te groot")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            raise ValidationError("Ongeldige JSON")
        if not isinstance(data, dict):
            raise ValidationError("Ongeldige JSON")
        return data

    def _guard(self):
        if self.path.startswith("/healthz"):
            return True
        if self._authorized():
            return True
        self._send(401, b"Inloggen vereist", "text/plain; charset=utf-8",
                   {"WWW-Authenticate": 'Basic realm="Babylog", charset="UTF-8"'})
        return False

    # ---------- routes ----------
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._guard():
            return
        url = urlparse(self.path)
        path = url.path
        if path == "/healthz":
            return self._send(200, b"ok", "text/plain")
        if path == "/api/config":
            return self._json(200, {"baby_name": BABY_NAME})
        if path == "/api/entries":
            qs = parse_qs(url.query)
            since = (qs.get("since") or [""])[0]
            with db() as conn:
                feeds = [dict(r) for r in conn.execute(
                    "SELECT id, ts, amount_ml, vitamin_d, note FROM feeds WHERE ts >= ? ORDER BY ts DESC, id DESC", (since,))]
                diapers = [dict(r) for r in conn.execute(
                    "SELECT id, ts, wet, dirty, temp_c, note FROM diapers WHERE ts >= ? ORDER BY ts DESC, id DESC", (since,))]
                last_feed = conn.execute(
                    "SELECT id, ts, amount_ml, vitamin_d, note FROM feeds ORDER BY ts DESC, id DESC LIMIT 1").fetchone()
                last_diaper = conn.execute(
                    "SELECT id, ts, wet, dirty, temp_c, note FROM diapers ORDER BY ts DESC, id DESC LIMIT 1").fetchone()
                oldest = conn.execute(
                    "SELECT MIN(ts) FROM (SELECT ts FROM feeds UNION ALL SELECT ts FROM diapers)").fetchone()[0]
            return self._json(200, {
                "feeds": feeds,
                "diapers": diapers,
                "last_feed": dict(last_feed) if last_feed else None,
                "last_diaper": dict(last_diaper) if last_diaper else None,
                "oldest": oldest,
            })
        if path == "/api/export.csv":
            return self._export_csv()
        return self._static(path)

    def do_POST(self):
        if not self._guard():
            return
        m = ROUTE_RE.match(urlparse(self.path).path)
        if not m or m.group(2):
            return self._json(404, {"error": "Niet gevonden"})
        table = m.group(1)
        try:
            row = CLEANERS[table](self._read_json())
        except ValidationError as e:
            return self._json(400, {"error": str(e)})
        cols = COLUMNS[table]
        with _lock, db() as conn:
            cur = conn.execute(
                "INSERT INTO %s (%s) VALUES (%s)" % (table, ", ".join(cols), ", ".join("?" * len(cols))),
                [row[c] for c in cols])
            row["id"] = cur.lastrowid
        return self._json(201, row)

    def do_PUT(self):
        if not self._guard():
            return
        m = ROUTE_RE.match(urlparse(self.path).path)
        if not m or not m.group(2):
            return self._json(404, {"error": "Niet gevonden"})
        table, rid = m.group(1), int(m.group(2))
        try:
            row = CLEANERS[table](self._read_json())
        except ValidationError as e:
            return self._json(400, {"error": str(e)})
        cols = COLUMNS[table]
        with _lock, db() as conn:
            cur = conn.execute(
                "UPDATE %s SET %s WHERE id = ?" % (table, ", ".join("%s = ?" % c for c in cols)),
                [row[c] for c in cols] + [rid])
        if cur.rowcount == 0:
            return self._json(404, {"error": "Niet gevonden"})
        row["id"] = rid
        return self._json(200, row)

    def do_DELETE(self):
        if not self._guard():
            return
        m = ROUTE_RE.match(urlparse(self.path).path)
        if not m or not m.group(2):
            return self._json(404, {"error": "Niet gevonden"})
        with _lock, db() as conn:
            cur = conn.execute("DELETE FROM %s WHERE id = ?" % m.group(1), (int(m.group(2)),))
        if cur.rowcount == 0:
            return self._json(404, {"error": "Niet gevonden"})
        return self._json(200, {"ok": True})

    # ---------- export & static ----------
    def _export_csv(self):
        out = io.StringIO()
        w = csv.writer(out, delimiter=";")
        w.writerow(["datum", "tijd", "soort", "ml", "vitamine_d", "plas", "poep", "temperatuur_c", "opmerking"])
        with db() as conn:
            rows = []
            for r in conn.execute("SELECT ts, amount_ml, vitamin_d, note FROM feeds"):
                rows.append((r["ts"], "voeding", r["amount_ml"], "ja" if r["vitamin_d"] else "nee",
                             "", "", "", r["note"]))
            for r in conn.execute("SELECT ts, wet, dirty, temp_c, note FROM diapers"):
                temp = "" if r["temp_c"] is None else str(r["temp_c"]).replace(".", ",")
                rows.append((r["ts"], "luier", "", "", "ja" if r["wet"] else "nee",
                             "ja" if r["dirty"] else "nee", temp, r["note"]))
        for r in sorted(rows, key=lambda x: x[0]):
            d, t = r[0].split("T")
            w.writerow([d, t, *r[1:]])
        body = ("﻿" + out.getvalue()).encode("utf-8")  # BOM zodat Excel UTF-8 snapt
        self._send(200, body, "text/csv; charset=utf-8",
                   {"Content-Disposition": 'attachment; filename="babylog.csv"'})

    def _static(self, path):
        if path == "/":
            path = "/index.html"
        full = os.path.realpath(os.path.join(STATIC_DIR, path.lstrip("/")))
        if not full.startswith(os.path.realpath(STATIC_DIR) + os.sep) or not os.path.isfile(full):
            return self._send(404, b"Niet gevonden", "text/plain; charset=utf-8")
        ext = os.path.splitext(full)[1]
        with open(full, "rb") as f:
            body = f.read()
        self._send(200, body, CONTENT_TYPES.get(ext, "application/octet-stream"))


def main():
    try:
        init_db()
    except (OSError, sqlite3.Error) as e:
        print("FOUT: kan database %s niet openen/aanmaken: %s" % (DB_PATH, e), flush=True)
        print("Controleer of de map schrijfbaar is (zie README, 'permission denied').", flush=True)
        raise SystemExit(1)
    httpd = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("Babylog draait op poort %d (database: %s)" % (PORT, DB_PATH), flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
