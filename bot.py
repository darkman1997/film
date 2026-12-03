#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bot Telegram per cercare film e sapere dove vederli, con dati legali.

Fonti dati:
  - Wikipedia in italiano (sempre attiva, nessuna chiave richiesta)
  - TMDB / The Movie Database (opzionale: aggiunge voto, durata, cast,
    "dove vederlo in streaming" e la ricerca per anno)

Nessun film viene riprodotto o scaricato: il bot dice solo cosa esiste
e dove si trova legalmente.
"""

import html
import json
import os
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

# ===================== CONFIGURAZIONE API =====================
# QUI stanno le API: sono tutte in questo blocco (righe 26-36).
# Per cambiare fonte dati basta cambiare questi indirizzi.
WIKI_API = "https://it.wikipedia.org/w/api.php"                      # ricerca Wikipedia
WIKI_PAGINA = "https://it.wikipedia.org/api/rest_v1/page/summary/"   # scheda Wikipedia
TMDB_API = "https://api.themoviedb.org/3"                            # The Movie Database
TMDB_IMG = "https://image.tmdb.org/t/p/w500"                         # locandine TMDB
PAESE = os.getenv("PAESE", "IT")                                     # paese per "dove vederlo"
# Chiave TMDB (gratuita): meglio nel secret TMDB_API_KEY, oppure incollala qui dopo "or".
TMDB_KEY = os.getenv("TMDB_API_KEY", "").strip() or ""
# ==============================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
RUN_MINUTI = float(os.getenv("RUN_MINUTI", "50"))
DRY = os.getenv("DRY", "") == "1"
STATO_FILE = "stato.json"

UA = "FilmBot/1.0 (+https://github.com/darkman1997/film)"

# Cache delle ultime ricerche per chat (per i bottoni)
CACHE = {}

CLASSICI = [
    "Casablanca", "Quarto potere", "Via col vento", "Il monello",
    "Ladri di biciclette", "Roma città aperta", "Miracolo a Milano",
    "La dolce vita", "8½", "Il sorpasso", "Il buono, il brutto, il cattivo",
    "C'era una volta il West", "Il padrino", "Apocalypse Now", "Taxi Driver",
    "Shining", "Blade Runner", "Ritorno al futuro", "I Goonies",
    "Il nome della rosa", "Nuovo Cinema Paradiso", "Le iene", "Pulp Fiction",
    "Il silenzio degli innocenti", "Schindler's List", "Forrest Gump",
    "Il Gladiatore", "Matrix", "La vita è bella", "Amélie",
    "Il signore degli anelli - La compagnia dell'anello", "Il cavaliere oscuro",
    "La grande bellezza", "Perfetti sconosciuti", "Parasite", "Il traditore",
    "C'era una volta in America", "Il gattopardo", "Sedotta e abbandonata",
    "Suspiria", "Profondo rosso", "Fantozzi", "Il marchese del Grillo",
]


# ------------------------------------------------------------------
# Rete
# ------------------------------------------------------------------
def http_json(url, tentativi=2, attesa=2):
    """GET -> JSON, con un paio di ritentativi."""
    ultimo = None
    for i in range(tentativi + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:  # rete, 404, JSON rotto...
            ultimo = e
            if i < tentativi:
                time.sleep(attesa)
    return {"__errore__": str(ultimo)}


def tmdb_get(percorso, parametri=None):
    if not TMDB_KEY:
        return {"__errore__": "nessuna chiave TMDB"}
    p = dict(parametri or {})
    p["api_key"] = TMDB_KEY
    p.setdefault("language", "it-IT")
    return http_json(TMDB_API + percorso + "?" + urllib.parse.urlencode(p))


def tg(metodo, **parametri):
    """Chiamata all'API Telegram."""
    if DRY:
        testo = parametri.get("text") or parametri.get("caption") or ""
        print(f"[DRY] {metodo}: {testo[:400]}")
        return {"ok": True, "result": {}}
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{metodo}"
    corpo = json.dumps(parametri).encode("utf-8")
    req = urllib.request.Request(
        url, data=corpo, headers={"Content-Type": "application/json", "User-Agent": UA}
    )
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8", "replace"))
        except Exception:
            return {"ok": False, "description": str(e)}
    except Exception as e:
        return {"ok": False, "description": str(e)}


# ------------------------------------------------------------------
# Wikipedia
# ------------------------------------------------------------------
def wiki_cerca(query, limite=6):
    """Cerca su Wikipedia e tiene solo le voci che sono davvero film."""
    p = {
        "action": "query",
        "list": "search",
        "srsearch": f"{query} film",
        "srlimit": min(limite + 5, 12),
        "srnamespace": 0,
        "format": "json",
    }
    d = http_json(WIKI_API + "?" + urllib.parse.urlencode(p))
    if "__errore__" in d:
        return []
    titoli = [r["title"] for r in d.get("query", {}).get("search", [])]
    if not titoli:
        return []

    # Le schede si scaricano in parallelo: la ricerca deve restare veloce.
    with ThreadPoolExecutor(max_workers=8) as pool:
        schede = list(pool.map(wiki_dettagli, titoli))

    risultati = []
    for titolo, scheda in zip(titoli, schede):
        if not scheda:
            continue
        descrizione = (scheda.get("descrizione") or "").lower()
        if "film" not in descrizione:
            continue
        scheda["titolo"] = scheda.get("titolo") or titolo
        risultati.append(scheda)
        if len(risultati) >= limite:
            break
    return risultati


def wiki_trama(titolo):
    """Legge la sezione "Trama" della voce: la scheda breve di Wikipedia è troppo corta."""
    p = {"action": "parse", "page": titolo, "prop": "sections", "format": "json"}
    d = http_json(WIKI_API + "?" + urllib.parse.urlencode(p))
    if "__errore__" in d:
        return ""
    indice = None
    for s in (d.get("parse", {}) or {}).get("sections", []):
        riga = (s.get("line") or "").lower()
        if riga.startswith("trama"):
            indice = s.get("index")
            break
    if not indice:
        return ""
    p = {"action": "parse", "page": titolo, "section": indice, "prop": "text", "format": "json"}
    d = http_json(WIKI_API + "?" + urllib.parse.urlencode(p))
    if "__errore__" in d:
        return ""
    testo = (d.get("parse", {}) or {}).get("text", {}).get("*", "")
    if not testo:
        return ""
    testo = re.sub(r"<style.*?</style>", " ", testo, flags=re.S | re.I)
    testo = re.sub(r"<sup.*?</sup>", " ", testo, flags=re.S | re.I)
    testo = re.sub(r"<[^>]+>", " ", testo)
    testo = html.unescape(testo)
    testo = re.sub(r"\[\s*\d+\s*\]|\[\s*modifica\s*\|\s*modifica wikitesto\s*\]", "", testo)
    testo = re.sub(r"\s+([,.;:!?])", r"\1", testo)
    testo = re.sub(r"\(\s+", "(", testo)
    testo = re.sub(r"\s+\)", ")", testo)
    testo = re.sub(r"\s+", " ", testo).strip()
    testo = re.sub(r"^Trama\s+", "", testo)
    return testo


def esc(testo):
    """Escape per l'HTML di Telegram: solo &, < e > (le entità numeriche non piacciono)."""
    return str(testo).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def accorcia(testo, massimo):
    """Taglia al massimo entro un confine di frase, senza spezzare le parole."""
    if len(testo) <= massimo:
        return testo
    pezzo = testo[:massimo]
    taglio = max(pezzo.rfind(". "), pezzo.rfind("! "), pezzo.rfind("? "))
    if taglio > massimo * 0.6:
        return pezzo[: taglio + 1]
    taglio = pezzo.rfind(" ")
    return pezzo[:taglio].rstrip() + "…"


def wiki_dettagli(titolo):
    url = WIKI_PAGINA + urllib.parse.quote(titolo.replace(" ", "_"), safe="")
    d = http_json(url)
    if "__errore__" in d or d.get("type", "") == "disambiguation":
        return None
    descrizione = d.get("description") or ""
    anno = ""
    m = re.search(r"\b(1[89]\d\d|20\d\d)\b", descrizione)
    if m:
        anno = m.group(1)
    titolo_pagina = d.get("title", titolo)
    nome = re.sub(r"\s*\((?:film[^)]*|film)\)$", "", titolo_pagina).strip()
    return {
        "fonte": "wiki",
        "titolo": titolo_pagina,
        "nome": nome or titolo_pagina,
        "anno": anno,
        "voto": None,
        "poster": (d.get("thumbnail") or {}).get("source"),
        "trama": d.get("extract", ""),
        "descrizione": descrizione,
        "link": (d.get("content_urls", {}).get("desktop", {}) or {}).get("page", ""),
    }


# ------------------------------------------------------------------
# TMDB
# ------------------------------------------------------------------
def tmdb_cerca(query, limite=6):
    d = tmdb_get("/search/movie", {"query": query, "include_adult": "false"})
    if "__errore__" in d:
        return []
    risultati = []
    for r in (d.get("results") or [])[:limite]:
        if not r.get("title"):
            continue
        risultati.append(
            {
                "fonte": "tmdb",
                "id": r["id"],
                "titolo": r["title"],
                "anno": (r.get("release_date") or "")[:4],
                "voto": round(r["vote_average"], 1) if r.get("vote_average") else None,
                "poster": (TMDB_IMG + r["poster_path"]) if r.get("poster_path") else None,
                "trama": r.get("overview") or "",
            }
        )
    return risultati


def tmdb_dettagli(item):
    d = tmdb_get(f"/movie/{item['id']}")
    if "__errore__" in d:
        return item
    generi = ", ".join(g["name"] for g in (d.get("genres") or [])[:3])
    minuti = d.get("runtime") or 0
    durata = ""
    if minuti:
        durata = f"{minuti // 60}h {minuti % 60:02d}m" if minuti >= 60 else f"{minuti}m"
    voto = round(d["vote_average"], 1) if d.get("vote_average") else None
    return {
        "fonte": "tmdb",
        "id": item["id"],
        "titolo": d.get("title") or item.get("titolo", ""),
        "anno": (d.get("release_date") or "")[:4],
        "voto": voto,
        "poster": (TMDB_IMG + d["poster_path"]) if d.get("poster_path") else item.get("poster"),
        "trama": d.get("overview") or item.get("trama", ""),
        "generi": generi,
        "durata": durata,
        "link": f"https://www.themoviedb.org/movie/{item['id']}?language=it",
    }


def tmdb_dove(item):
    """Dove si vede in streaming/acqisto nel paese configurato (dati JustWatch)."""
    d = tmdb_get(f"/movie/{item['id']}/watch/providers")
    if "__errore__" in d:
        return "", ""
    paese = (d.get("results") or {}).get(PAESE) or {}
    if not paese:
        return "", ""
    gruppi = [("flatrate", "incluso"), ("free", "gratis"), ("ads", "gratis con pubblicità"),
              ("rent", "noleggio"), ("buy", "acquisto")]
    voci = []
    for chiave, etichetta in gruppi:
        for p in paese.get(chiave) or []:
            nome = p.get("provider_name")
            if nome and nome not in [v[0] for v in voci]:
                voci.append((nome, etichetta))
    testo = ", ".join(f"{n} ({e})" for n, e in voci[:8])
    return testo, paese.get("link", "")


def tmdb_per_anno(anno, limite=6):
    d = tmdb_get(
        "/discover/movie",
        {
            "primary_release_year": str(anno),
            "sort_by": "vote_count.desc",
            "include_adult": "false",
            "vote_count.gte": "50",
        },
    )
    if "__errore__" in d:
        return []
    out = []
    for r in (d.get("results") or [])[:limite]:
        if not r.get("title"):
            continue
        out.append(
            {
                "fonte": "tmdb",
                "id": r["id"],
                "titolo": r["title"],
                "anno": (r.get("release_date") or "")[:4],
                "voto": round(r["vote_average"], 1) if r.get("vote_average") else None,
                "poster": (TMDB_IMG + r["poster_path"]) if r.get("poster_path") else None,
                "trama": r.get("overview") or "",
            }
        )
    return out


# ------------------------------------------------------------------
# Ricerca unificata
# ------------------------------------------------------------------
def cerca(query, limite=6):
    if TMDB_KEY:
        risultati = tmdb_cerca(query, limite)
        if risultati:
            return risultati
    return wiki_cerca(query, limite)


def dettaglio(item):
    if item["fonte"] == "tmdb":
        item = tmdb_dettagli(item)
        streaming, link_justwatch = tmdb_dove(item)
        righe = [f"🎬 <b>{esc(item['titolo'])}</b> ({item.get('anno') or '—'})"]
        particolari = []
        if item.get("voto"):
            particolari.append(f"⭐ {item['voto']}/10")
        if item.get("generi"):
            particolari.append(f"🎭 {esc(item['generi'])}")
        if item.get("durata"):
            particolari.append(f"⏱ {item['durata']}")
        if particolari:
            righe.append(" · ".join(particolari))
        righe.append("")
        trama = item.get("trama") or "Nessuna trama disponibile."
        righe.append(esc(trama[:700]))
        if streaming:
            righe.append("")
            righe.append(f"📺 <b>Dove vederlo</b> ({PAESE}): {esc(streaming)}")
        link = link_justwatch or item.get("link") or ""
        if link:
            righe.append(f"🔗 {esc(link)}")
        return "\n".join(righe), item.get("poster")

    det = item if item.get("link") else wiki_dettagli(item["titolo"])
    if not det:
        return "Non trovo la scheda di questo film su Wikipedia.", None
    righe = [f"🎬 <b>{esc(det.get('nome') or det['titolo'])}</b>"]
    if det.get("descrizione"):
        righe.append(f"<i>{esc(det['descrizione'])}</i>")
    righe.append("")
    trama = det.get("trama") or ""
    if len(trama) < 400:
        trama = wiki_trama(det["titolo"]) or trama
    righe.append(esc(accorcia(trama, 800)))
    if det.get("link"):
        righe.append("")
        righe.append(f"🔗 {esc(det['link'])}")
    return "\n".join(righe), det.get("poster")


# ------------------------------------------------------------------
# Messaggi
# ------------------------------------------------------------------
BENVENUTO = (
    "🎬 <b>Film</b>\n\n"
    "Scrivimi il titolo di un film e ti dico anno, trama e dove vederlo "
    "legalmente. Funziona anche con i film vecchi.\n\n"
    "Comandi:\n"
    "/casuale — un classico a caso\n"
    "/anno 1985 — i film più noti di quell'anno\n"
    "/aiuto — questo messaggio\n\n"
    "Qui non si guardano film: niente streaming, solo informazioni e link legali.\n"
    "Con la chiave TMDB gratuita aggiungo voto e dove vederlo in streaming."
)

AIUTO = BENVENUTO


def manda(chat_id, testo, tastiera=None):
    """sendMessage con ripiego in testo semplice se l'HTML non piace a Telegram."""
    kw = {
        "chat_id": chat_id,
        "text": testo[:4096],
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if tastiera:
        kw["reply_markup"] = {"inline_keyboard": tastiera}
    r = tg("sendMessage", **kw)
    if not r.get("ok"):
        semplice = re.sub(r"<[^>]+>", "", html.unescape(testo))[:4096]
        kw.pop("parse_mode", None)
        kw.pop("reply_markup", None)
        kw["text"] = semplice
        r = tg("sendMessage", **kw)
    return r


def invia_lista(chat_id, query, risultati):
    righe = [f"🔎 Risultati per «{esc(query)}»:"]
    tastiera = []
    for i, r in enumerate(risultati):
        nome = r.get("nome") or r["titolo"]
        anno = f" ({r['anno']})" if r.get("anno") else ""
        righe.append(f"{i + 1}. {esc(nome)}{anno}")
        etichetta = f"{nome}{anno}"
        tastiera.append([{"text": etichetta[:60], "callback_data": f"r{i}"}])
    CACHE[str(chat_id)] = risultati
    manda(chat_id, "\n".join(righe), tastiera)


def invia_dettaglio(chat_id, item):
    testo, poster = dettaglio(item)
    if poster and len(testo) <= 1000:
        r = tg("sendPhoto", chat_id=chat_id, photo=poster, caption=testo, parse_mode="HTML")
        if r.get("ok"):
            return
    manda(chat_id, testo)


# ------------------------------------------------------------------
# Gestione aggiornamenti
# ------------------------------------------------------------------
def gestisci(u):
    if "callback_query" in u:
        cq = u["callback_query"]
        chat_id = cq["message"]["chat"]["id"]
        dati = cq.get("data", "")
        tg("answerCallbackQuery", callback_query_id=cq["id"])
        if dati.startswith("r"):
            try:
                indice = int(dati[1:])
                item = CACHE.get(str(chat_id), [])[indice]
            except Exception:
                manda(chat_id, "Rifai la ricerca, questo bottone è scaduto.")
                return
            invia_dettaglio(chat_id, item)
        return

    msg = u.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    testo = (msg.get("text") or "").strip()
    if not chat_id or not testo:
        return

    if testo.startswith("/"):
        comando, _, resto = testo.partition(" ")
        comando = comando.split("@")[0].lower()
        if comando in ("/start", "/aiuto", "/help"):
            manda(chat_id, BENVENUTO)
            return
        if comando == "/casuale":
            titolo = random.choice(CLASSICI)
            risultati = cerca(titolo, 3)
            if risultati:
                invia_dettaglio(chat_id, risultati[0])
            else:
                manda(chat_id, "Oggi non trovo il classico estratto, riprova.")
            return
        if comando == "/anno":
            anno = resto.strip()
            if not re.fullmatch(r"1[89]\d\d|20\d\d", anno):
                manda(chat_id, "Scrivi l'anno così: /anno 1985")
                return
            if not TMDB_KEY:
                manda(chat_id, "La ricerca per anno richiede la chiave TMDB gratuita (vedi README).")
                return
            risultati = tmdb_per_anno(anno)
            if risultati:
                invia_lista(chat_id, f"film del {anno}", risultati)
            else:
                manda(chat_id, f"Nessun film trovato per il {anno}.")
            return
        # comando sconosciuto: trattato come ricerca
        testo = resto or comando.lstrip("/")

    if len(testo) < 2:
        manda(chat_id, "Scrivimi il titolo di un film.")
        return
    if len(testo) > 120:
        testo = testo[:120]

    risultati = cerca(testo)
    if not risultati:
        manda(chat_id, "Nessun film trovato. Prova con un altro titolo.")
        return
    invia_lista(chat_id, testo, risultati)


# ------------------------------------------------------------------
# Stato e ciclo
# ------------------------------------------------------------------
def carica_stato():
    try:
        with open(STATO_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def salva_stato(dati):
    try:
        with open(STATO_FILE, "w", encoding="utf-8") as f:
            json.dump(dati, f, ensure_ascii=False)
    except Exception as e:
        print("stato non salvato:", e)


def main():
    if not BOT_TOKEN and not DRY:
        print("Manca BOT_TOKEN")
        return 1
    if not TMDB_KEY:
        print("Nota: senza TMDB_API_KEY uso solo Wikipedia (niente voto/streaming/anno).")

    stato = carica_stato()
    offset = int(stato.get("offset", 0))
    scadenza = time.time() + RUN_MINUTI * 60
    print(f"Avvio: offset {offset}, giro di {RUN_MINUTI} minuti")

    while time.time() < scadenza:
        dati = tg("getUpdates", offset=offset, timeout=25,
                  allowed_updates=["message", "callback_query"])
        if not dati.get("ok"):
            print("getUpdates:", dati.get("description") or dati)
            time.sleep(3)
            continue
        for u in dati.get("result", []):
            offset = u["update_id"] + 1
            try:
                gestisci(u)
            except Exception as e:
                print("errore su update", u.get("update_id"), ":", e)
            salva_stato({"offset": offset})

    salva_stato({"offset": offset})
    print("Giro finito, offset", offset)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
