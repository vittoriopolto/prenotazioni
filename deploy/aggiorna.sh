#!/bin/sh
# Dipendenze, database e file statici, poi riavvio. Dopo ogni git pull:
#   sudo ./deploy/aggiorna.sh
set -e
cd "$(dirname "$0")/.."
[ "$(id -u)" = 0 ] || { echo "ERRORE: lancialo con sudo." >&2; exit 1; }

# Tutto resta del proprietario della cartella: root serve solo per il riavvio.
UTENTE=$(stat -c %U .)
come_utente() { runuser -u "$UTENTE" -- env HOME="$(getent passwd "$UTENTE" | cut -d: -f6)" "$@"; }

[ -d .venv ] || come_utente python3 -m venv .venv
come_utente .venv/bin/pip install -q --disable-pip-version-check -r requirements.txt
come_utente .venv/bin/python manage.py migrate --noinput
come_utente .venv/bin/python manage.py collectstatic --noinput
if systemctl is-enabled -q prenotazioni 2>/dev/null; then systemctl restart prenotazioni; fi
