#!/bin/sh
# Zorgt dat de datamap schrijfbaar is, ook als Docker hem als root heeft aangemaakt
# (gebruikelijk op Synology/QNAP), en start de app daarna als gewone gebruiker.
set -e
DATA_DIR="$(dirname "${DB_PATH:-/data/babylog.db}")"

if [ "$(id -u)" = "0" ]; then
  mkdir -p "$DATA_DIR"
  chown -R babylog:babylog "$DATA_DIR" 2>/dev/null || true
  if su-exec babylog test -w "$DATA_DIR"; then
    exec su-exec babylog "$@"
  fi
  echo "Let op: $DATA_DIR is niet schrijfbaar voor gebruiker babylog; app draait als root." >&2
fi
exec "$@"
