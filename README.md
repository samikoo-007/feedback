# Palaute

Pieni FastAPI-sovellus anonyymin palautteen keräämiseen kutsulinkeillä. Vastaaja avaa henkilökohtaisen kutsun (tunniste ja nelinumeroinen PIN-koodi), valitsee roolinsa, antaa suositteluarvosanan 0–10, valitsee enintään kolme vahvuutta ja voi jättää vapaan kommentin. Hallintasivulla lähetetään kutsut ja katsotaan yhteenveto.

Käyttöliittymä on suomeksi, ruotsiksi ja englanniksi. Ulkoasu on Piirustussarja-järjestelmän mukainen (`app/static/ulkoasu/`). Sivut eivät lataa ulkopuolisia skriptejä eivätkä fontteja.

## Rakenne

| Polku | Sisältö |
|---|---|
| `app/main.py` | Reitit, evästeet, yritysrajoitus |
| `app/db.py` | SQLite: kutsut, vastaukset, asetukset |
| `app/auth.py` | PBKDF2-hashit, allekirjoitetut evästeet |
| `app/config.py` | Asetukset ympäristömuuttujista, kohteet tiedostosta |
| `app/set_admin_password.py` | Hallinnan salasanan vaihto |
| `app/static/` | Sivut, tyylit ja käännökset |
| `mock/` | Ulkoasun luonnokset |
| `tests/` | Testit |

## Asennus

```sh
python3 -m venv .venv
.venv/bin/pip install -r app/requirements.txt
cp .env.example "$FEEDBACK_HOME/.env"                 # täytä arvot, chmod 600
cp targets.example.json "$FEEDBACK_HOME/targets.json"  # omat kohteet
.venv/bin/uvicorn main:app --app-dir app --host 127.0.0.1 --port 8520
```

`FEEDBACK_HOME` (oletus `/home/feedback`) sisältää `.env`-tiedoston, `targets.json`-tiedoston, tietokannan (`data/`) ja lokit (`logs/`). Mikään niistä ei kuulu versionhallintaan.

Hallinnan salasana: `ADMIN_PASSWORD` luo ensimmäisessä käynnistyksessä hashin tietokantaan, minkä jälkeen rivin voi poistaa. Salasana vaihdetaan komennolla `python app/set_admin_password.py`.

## Tietoturva

- Aja sovellus vain paikallisessa osoitteessa käänteisen välityspalvelimen tai tunnelin takana, joka hoitaa HTTPS:n.
- Suojaa `/admin` ja `/api/admin/*` lisäksi välityspalvelimen kirjautumisella (esim. Cloudflare Access). Kutsureitit (`/`, `/api/verify-access`, `/api/submit`) jäävät julkisiksi.
- Kutsun avaus ja hallinnan kirjautuminen lukittuvat kolmen väärän yrityksen jälkeen (30 s, sitten 24 h).
- Tietoturvahavainnot: ota yhteyttä yksityisesti, älä avaa julkista issueta.

## Testit

```sh
.venv/bin/pip install pytest httpx
.venv/bin/pytest -q
```

## Lisenssit

- Koodi: MIT, ks. `LICENSE`.
- Fontit: SIL Open Font License 1.1, ks. `app/static/ulkoasu/fontit/OFL.txt`.
- Piirustussarja-tyylitiedosto `app/static/ulkoasu/ulkoasu.css`: kaikki oikeudet pidätetään (ei MIT).
