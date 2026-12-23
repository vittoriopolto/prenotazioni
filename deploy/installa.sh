#!/bin/sh
# Prima installazione su un VPS con Caddy. Si può rilanciare senza danni:
#   sudo ~/apps/prenotazioni/deploy/installa.sh
set -e
cd "$(dirname "$0")/.."
CARTELLA=$(pwd)
DOMINIO=$(sed -n 's/^PRENOTAZIONI_HOST=//p' .env)
CADDYFILE=${CADDYFILE:-/etc/caddy/Caddyfile}

errore() { echo "ERRORE: $*" >&2; exit 1; }

# Controlli, prima di toccare qualsiasi cosa.
[ "$(id -u)" = 0 ] || errore "lancialo con sudo."
systemctl is-active -q caddy || errore "il servizio caddy non è attivo. Mandami l'output di: sudo ss -ltnp"
systemctl show caddy -p ExecStart | grep -qF -- "$CADDYFILE" ||
    errore "Caddy non usa $CADDYFILE. Mandami l'output di: systemctl show caddy -p ExecStart"
[ -f "$CADDYFILE" ] || errore "non trovo $CADDYFILE."

if ! python3 -c 'import ensurepip, venv' 2>/dev/null; then
    apt-get update -q && apt-get install -y -q python3-venv
fi

# L'app gira con l'utente che possiede la cartella, mai come root.
if [ "$(stat -c %U .)" = root ]; then
    [ -n "$SUDO_USER" ] && [ "$SUDO_USER" != root ] || errore "lancialo con sudo dal tuo utente, non da root."
    chown -R "$SUDO_USER:" .
fi
UTENTE=$(stat -c %U .)

# La porta si sceglie la prima volta: la prima libera che nessun altro sito usa già.
UNITA=/etc/systemd/system/prenotazioni.service
PORTA=
if [ -f "$UNITA" ]; then PORTA=$(sed -n 's/.*127\.0\.0\.1:\([0-9][0-9]*\).*/\1/p' "$UNITA"); fi
if [ -z "$PORTA" ]; then
    PORTA=8018
    while [ -n "$(ss -ltnH "sport = :$PORTA")" ] ||
        grep -rqsE ":$PORTA([^0-9]|\$)" "$(dirname "$CADDYFILE")" /etc/systemd/system; do
        PORTA=$((PORTA + 1))
    done
fi

./deploy/aggiorna.sh

sed -e "s|@CARTELLA@|$CARTELLA|" -e "s|@UTENTE@|$UTENTE|" -e "s|@PORTA@|$PORTA|" \
    deploy/prenotazioni.service > "$UNITA"
systemctl daemon-reload
systemctl enable prenotazioni
systemctl restart prenotazioni
curl -fs -o /dev/null --retry 15 --retry-connrefused --retry-delay 1 "http://127.0.0.1:$PORTA/entra/" ||
    errore "l'app non risponde. Mandami l'output di: journalctl -u prenotazioni -n 40"

# Aggiunge il sito in fondo al Caddyfile, senza toccare quelli già presenti.
if grep -qF "$DOMINIO" "$CADDYFILE"; then
    echo "$DOMINIO è già nel Caddyfile: lo lascio com'è (deve puntare a 127.0.0.1:$PORTA)."
else
    COPIA="$CADDYFILE.prima-di-prenotazioni"
    cp -p "$CADDYFILE" "$COPIA"
    printf '\n%s {\n\treverse_proxy 127.0.0.1:%s\n}\n' "$DOMINIO" "$PORTA" >> "$CADDYFILE"
    # Se la configurazione non va, Caddy continua con quella vecchia e il file torna com'era.
    if ! caddy adapt --config "$CADDYFILE" --adapter caddyfile > /dev/null || ! systemctl reload caddy; then
        cat "$COPIA" > "$CADDYFILE"
        errore "Caddy ha rifiutato la modifica: ho ripristinato il Caddyfile, gli altri siti non sono cambiati."
    fi
fi

echo "Aspetto il certificato https..."
for _ in 1 2 3 4 5 6 7 8 9 10; do
    if curl -fsS -o /dev/null --max-time 5 "https://$DOMINIO/entra/" 2>/dev/null; then
        echo "Fatto: https://$DOMINIO"
        exit 0
    fi
    sleep 3
done
echo "L'app è attiva, ma https://$DOMINIO non risponde ancora: controlla che il dominio punti a questo VPS."
