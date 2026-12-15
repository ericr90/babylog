# 🍼 Babylog

Eenvoudige web-app voor de telefoon om bij te houden:

- **Voedingen**: hoeveel ml, of er vitamine D is gegeven, met datum en tijd
- **Luiers**: plas (💧) en/of poep (💩), temperatuur (optioneel), met datum en tijd

Gemaakt om met zo min mogelijk tikken te werken:

| Actie | Tikken |
|---|---|
| Voeding toevoegen (zelfde hoeveelheid als vorige keer) | 2 (*Voeding* → *Opslaan*) |
| Voeding met andere hoeveelheid | 3 (*Voeding* → *135* → *Opslaan*) |
| Plasluier | 2 (*Luier* → *Opslaan*) |
| Poepluier + temperatuur | 4–5 (*Luier* → 💩 → *+* (start bij laatst gemeten temp.) → *Opslaan*) |

Verder:
- Datum en tijd staan standaard op **nu**, met snelknoppen *Nu* en *−15m* voor wat je achteraf invoert.
- Bovenaan zie je **hoe lang geleden** de laatste voeding en luier was.
- Een balk laat zien of **vitamine D** vandaag al is gegeven (geel = nog niet; tik erop om het bij een voeding te registreren). Per dag staat ☀️✓ of ☀️✗ in het overzicht.
- Per dag zie je het totaal: ml, aantal voedingen, aantal plas- en poepluiers. Bij elke voeding staat de tijd sinds de vorige voeding.
- Tik op een regel om hem te **bewerken of te verwijderen**. Na opslaan kun je met **Ongedaan maken** een vergissing terugdraaien.
- **Export naar CSV** (opent in Excel/Numbers) via het menu `⋯`.
- Werkt met meerdere telefoons tegelijk (beide ouders). Alles staat centraal op de NAS.
- Ondersteunt de donkere modus, handig 's nachts.
- Je kunt de app **op je beginscherm zetten**, dan opent hij als een gewone app.

Geen externe afhankelijkheden: Python-standaardbibliotheek + SQLite. Image ± 50 MB.

---

## Installatie op de NAS

### 1. Image laten bouwen door GitHub

Bij elke push naar `main` bouwt GitHub Actions automatisch een Docker-image (amd64 + arm64)
en zet die in GitHub Container Registry: `ghcr.io/<jouw-github-naam>/babylog:latest`.

Is je repository **privé**, dan is het package standaard ook privé. Kies één van deze twee:
- Maak het package openbaar: GitHub → je profiel → *Packages* → `babylog` → *Package settings* → *Change visibility* → Public
  (er zit geen persoonlijke data in de image; de data staat alleen op je NAS), **of**
- Log op de NAS in bij ghcr.io met een *Personal Access Token* met recht `read:packages`:
  `docker login ghcr.io -u <github-naam>`

### 2. Container starten

Zet `docker-compose.yml` op de NAS (bv. in `/volume1/docker/babylog/`) en vervang `OWNER` door je
GitHub-gebruikersnaam **in kleine letters**. Pas eventueel `BABY_NAME` aan.

**Synology (Container Manager):** *Project* → *Maken* → kies de map → *Bestaande docker-compose.yml gebruiken* → *Volgende* → *Klaar*.

**QNAP (Container Station):** *Applications* → *Create* → plak de inhoud van `docker-compose.yml`.

**Via SSH:**
```sh
cd /volume1/docker/babylog
docker compose up -d
```

Open daarna op je telefoon `http://<ip-van-nas>:8080` en kies **Zet op beginscherm**
(iPhone: deelknop in Safari; Android: menu in Chrome).

> De container maakt de map `./data` zelf schrijfbaar. Lukt dat niet (bv. op een netwerkshare), dan
> draait de app als root en staat er een melding in de log.

### Alternatief: bouwen op de NAS zelf

Clone de repo op de NAS, zet in `docker-compose.yml` de regel `image:` in commentaar, haal het
commentaar weg bij `build: .` en draai `docker compose up -d --build`.

### Updaten

```sh
docker compose pull && docker compose up -d
```
(of in Container Manager: *Project* → *Actie* → *Bouwen*). Je data blijft bewaard in `./data`.

---

## Instellingen (environment variables)

| Variabele | Standaard | Betekenis |
|---|---|---|
| `BABY_NAME` | `Baby` | Naam bovenaan in de app |
| `TZ` | `Europe/Amsterdam` | Tijdzone van de container (alleen voor logs; tijden komen van de telefoon) |
| `AUTH_USER` / `AUTH_PASSWORD` | leeg | Zet je deze, dan vraagt de app om in te loggen (HTTP Basic Auth). Aan te raden als de app buiten je thuisnetwerk bereikbaar is. Gebruik dan ook HTTPS, bv. via de reverse proxy van je NAS. |
| `PORT` | `8080` | Poort binnen de container |
| `DB_PATH` | `/data/babylog.db` | Locatie van de database |

## Back-up

Alle data staat in één bestand: `./data/babylog.db` (SQLite). Neem die map mee in je NAS-back-up
(bv. Hyper Backup). Of gebruik de CSV-export in de app.

## Lokaal ontwikkelen

```sh
DB_PATH=./data/babylog.db python3 app/server.py
# open http://localhost:8080
```

## API

| Methode | Pad | |
|---|---|---|
| GET | `/api/entries?since=2026-12-01T00:00` | voedingen + luiers vanaf datum |
| POST / PUT / DELETE | `/api/feeds[/id]` | `{"ts":"2026-12-14T08:10","amount_ml":90,"note":""}` |
| POST / PUT / DELETE | `/api/diapers[/id]` | `{"ts":"…","wet":true,"dirty":false,"temp_c":36.8,"note":""}` |
| GET | `/api/export.csv` | alles als CSV |
| GET | `/healthz` | health check |
