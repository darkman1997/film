# Film 🎬

Bot Telegram per cercare film: titolo, anno, trama e — con la chiave TMDB —
voto e dove vederli **legalmente** in streaming, noleggio o acquisto.

Funziona anche con i film vecchi: la fonte principale è Wikipedia in italiano,
che copre tutto il cinema dal 1895 a oggi.

Il bot **non riproduce e non scarica film**: nessun link pirata, solo
informazioni e rimandi legali.

## Cosa sa fare

- Scrivi il titolo (`il padrino`, `fantozzi`, `casablanca`) e ricevi i film trovati
- Tocca un risultato e vedi scheda, locandina, anno, trama e link
- `/casuale` — un classico a caso dalla lista
- `/anno 1985` — i film più noti di quell'anno (serve la chiave TMDB)
- `/aiuto` — istruzioni

## Dove sono le API

Tutte nel file **`bot.py`**, blocco **righe 26–36**:

| riga | cosa |
|---|---|
| 28 | `WIKI_API` — ricerca su Wikipedia |
| 29 | `WIKI_PAGINA` — scheda di un film su Wikipedia |
| 30 | `TMDB_API` — The Movie Database (voto, streaming, ricerca per anno) |
| 31 | `TMDB_IMG` — locandine TMDB |
| 33 | `PAESE` — paese usato per "dove vederlo" (default `IT`) |
| 35 | `TMDB_KEY` — chiave TMDB, se non usi il secret |

Per cambiare fonte dati basta cambiare quegli indirizzi: tutto il resto del
file passa da lì.

## Chiave TMDB (facoltativa ma consigliata)

Senza chiave il bot funziona lo stesso, ma con i soli dati Wikipedia: niente
voto, niente "dove vederlo", niente ricerca per anno.

1. Registrati gratis su https://www.themoviedb.org/signup
2. Impostazioni → API → richiedi una chiave (v3), è immediata
3. Incollala nel secret `TMDB_API_KEY` della repo, oppure alla riga 35 di `bot.py`

## Token del bot

Il token Telegram sta nel secret **`BOT_TOKEN`** della repo (Settings → Secrets
and variables → Actions). Non va mai scritto nel codice: la repo è pubblica e
il token verrebbe revocato.

## Come gira

`.github/workflows/bot.yml`:

- ogni giro resta acceso 50 minuti e alla fine rilancia da solo il successivo;
- un cron ogni 6 ore riaccende la catena se si fosse fermata;
- la posizione dei messaggi già letti è salvata in `stato.json` e committata,
  così un riavvio non risponde due volte.

## In locale

```bash
BOT_TOKEN="123456:ABC..." python3 bot.py
```

Nessuna dipendenza da installare: solo la libreria standard di Python 3.
