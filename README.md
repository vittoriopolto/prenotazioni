# Prenotazioni

Viaggi, notti e alloggi in un posto solo: per ogni giorno la città, il programma e le proposte su dove dormire, con un promemoria di cosa è già prenotato.

## Come si usa

1. **Nuovo viaggio**: nome, destinazione, partenza, ritorno, partecipanti e, se vuoi, una foto. Senza foto c'è un disegno.
2. Nella pagina del viaggio c'è un blocco per ogni giorno. Scrivi la città e cosa si fa: si salva da solo.
3. Con **Proposta** aggiungi un posto dove dormire: nome, hotel o appartamento, cucina, link, indirizzo e prezzo totale. Il prezzo a persona si calcola da solo; dal link si riconoscono Booking e Airbnb. L'indirizzo si incolla a mano e apre Google Maps; senza, un hotel si cerca per nome e città.
4. **Segna prenotato** conferma la proposta e la porta tra i prenotati, con le notti che mancano e il totale.

Una proposta può valere per più notti di fila: se hai già scritto la stessa città sui giorni seguenti, il numero di notti è già compilato. Se cambi le date del viaggio non si cancella niente: gli alloggi rimasti fuori vengono segnalati.

**Calendario** mostra, mese per mese, i giorni occupati dai viaggi, ognuno con un colore uguale nelle celle e nel box a fianco. Nel box ci sono le iniziali di chi partecipa. Toccando un giorno libero si crea un viaggio da quella data; può durare anche un giorno solo.

Le spunte con i nomi (Gomi, Ale e Vitto) sono tutte attive all'inizio e si vede tutto. Togliendone qualcuna restano i viaggi e gli eventi a cui partecipa almeno una delle persone spuntate; senza spunte non si vede niente. Gli ospiti non hanno la spunta, ma si vedono con la loro iniziale e dividono i costi.

Con **Nuovo evento** si segna un appuntamento che sta solo nel calendario: testo, date, partecipanti e tipo (✈️, 📸 o Chieri, che ha la sua spunta tra i filtri del calendario).

Ogni viaggio è di tipo ✈️ viaggio, 📸 lavoro o entrambi. Le due spunte in alto valgono per elenco e calendario e restano salvate nel browser. Nascondono soltanto: chi ha la password può rimetterle.

Gli ospiti si aggiungono scrivendone il nome nel modulo del viaggio. Le persone, con il colore HEX delle iniziali e la spunta nel calendario, si gestiscono in `/admin/`: si entra con la password del sito, senza un account a parte.

## Installazione sul VPS

Serve un VPS Ubuntu o Debian con Python 3.10 o superiore e Caddy come servizio di sistema. Punta `prenotazioni.phvitto.app` al VPS, poi:

```sh
git clone -b main https://github.com/vittoriopolto/prenotazioni ~/apps/prenotazioni
sudo ~/apps/prenotazioni/deploy/installa.sh
```

Lo script avvia l'app con il tuo utente, sulla prima porta libera a partire dalla 8018, e aggiunge il sito in fondo a `/etc/caddy/Caddyfile`, senza toccare gli altri. Prima ne salva una copia in `Caddyfile.prima-di-prenotazioni`; se Caddy rifiuta la modifica, la annulla. Al certificato https pensa Caddy.

Dominio e password sono in `.env`. Ogni dispositivo chiede la password una volta e la ricorda per 60 giorni. Per cambiarla modifica `.env` e lancia `sudo systemctl restart prenotazioni`: tutti dovranno inserire quella nuova.

Per aggiornare a mano: `cd ~/apps/prenotazioni && git pull && sudo ./deploy/aggiorna.sh`. Database, foto e chiave segreta stanno tutti in `data/`.

## Deploy automatico

A ogni push su `main` GitHub lancia i test e poi aggiorna il VPS, come per gli altri progetti. Si prepara una volta sola:

1. In `~/apps/deploy.sh` aggiungi `|prenotazioni` ai nomi nella riga del `case`.
2. Crea la chiave e autorizzala solo per il deploy:

   ```sh
   ssh-keygen -t ed25519 -N "" -C "github-prenotazioni" -f ~/.ssh/github_deploy_prenotazioni
   echo "command=\"/home/phvitto/apps/deploy.sh\",no-port-forwarding,no-agent-forwarding,no-X11-forwarding,no-pty $(cat ~/.ssh/github_deploy_prenotazioni.pub)" >> ~/.ssh/authorized_keys
   cat ~/.ssh/github_deploy_prenotazioni
   ```

3. Copia la chiave privata stampata in un nuovo [secret](https://github.com/vittoriopolto/prenotazioni/settings/secrets/actions/new) chiamato `DEPLOY_SSH_KEY`, poi cancellala dal server con `rm ~/.ssh/github_deploy_prenotazioni`.

Finché il secret non c'è, a ogni push partono solo i test.

## Sul proprio computer

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
PRENOTAZIONI_DEBUG=1 .venv/bin/python manage.py migrate
PRENOTAZIONI_DEBUG=1 .venv/bin/python manage.py runserver 0.0.0.0:8000
.venv/bin/python manage.py test
```
