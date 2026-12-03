import os
import re
import json
import time
import html
import urllib.parse
import urllib.request

# ============================================================
# CONFIGURAZIONE
# Imposta BOT_TOKEN e TMDB_API_KEY nei GitHub Actions Secrets.
# DejaVu: gli endpoint vanno verificati sul repository/API
# prima di abilitarli; non vengono inventati in questo file.
# ============================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
TMDB_KEY = os.getenv("TMDB_API_KEY", "").strip()
RUN_MINUTI = int(os.getenv("RUN_MINUTI", "50"))

TMDB = "https://api.themoviedb.org/3"
TMDB_IMG = "https://image.tmdb.org/t/p/w500"
JIKAN = "https://api.jikan.moe/v4"

STATE_FILE = "stato.json"
CACHE = {}
RICERCA_IN_ATTESA = {}


def http_get(url, timeout=30):
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "TelegramMediaBot/1.0"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        print(f"HTTP GET error: {exc}")
        return {}


def telegram(method, params=None):
    if not BOT_TOKEN:
        return {}
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    data = urllib.parse.urlencode(params or {}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"}
    )
    try:
        with urllib.request.urlopen(req, timeout=35) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        print(f"Telegram {method} error: {exc}")
        return {}


def tmdb_get(endpoint, params=None):
    if not TMDB_KEY:
        return {}
    query = dict(params or {})
    query.update({"api_key": TMDB_KEY, "language": "it-IT"})
    url = f"{TMDB}{endpoint}?{urllib.parse.urlencode(query)}"
    return http_get(url)


def jikan_get(endpoint, params=None):
    url = f"{JIKAN}{endpoint}?{urllib.parse.urlencode(params or {})}"
    return http_get(url)


def esc(value):
    return html.escape(str(value or ""))


def send_message(chat_id, text, keyboard=None):
    params = {
        "chat_id": chat_id,
        "text": text[:4096],
        "parse_mode": "HTML",
        "disable_web_page_preview": "true"
    }
    if keyboard:
        params["reply_markup"] = json.dumps(
            {"inline_keyboard": keyboard}, ensure_ascii=False
        )
    result = telegram("sendMessage", params)
    if not result.get("ok"):
        params.pop("parse_mode", None)
        params.pop("reply_markup", None)
        params["text"] = re.sub(r"<[^>]+>", "", text)[:4096]
        telegram("sendMessage", params)


def send_photo(chat_id, photo, caption):
    if not photo:
        send_message(chat_id, caption)
        return
    result = telegram("sendPhoto", {
        "chat_id": chat_id,
        "photo": photo,
        "caption": caption[:1024],
        "parse_mode": "HTML"
    })
    if not result.get("ok"):
        send_message(chat_id, caption)


def answer_callback(callback_id):
    telegram("answerCallbackQuery", {"callback_query_id": callback_id})


def main_menu(chat_id):
    keyboard = [
        [
            {"text": "🎌 Anime", "callback_data": "cat:anime"},
            {"text": "🎬 Film", "callback_data": "cat:movie"}
        ],
        [{"text": "📺 Serie TV", "callback_data": "cat:tv"}],
        [{"text": "🔥 Tendenze", "callback_data": "trending"}],
        [{"text": "🆕 Ultime uscite", "callback_data": "latest"}],
        [{"text": "🔎 Cerca", "callback_data": "search:all"}]
    ]
    send_message(
        chat_id,
        "🎬 <b>MEDIA CENTER</b>\n\nScegli cosa vuoi cercare:",
        keyboard
    )


def category_menu(chat_id, category):
    names = {"movie": "🎬 FILM", "tv": "📺 SERIE TV", "anime": "🎌 ANIME"}
    keyboard = [
        [{"text": "⭐ Popolari", "callback_data": f"browse:{category}:popular"}],
        [{"text": "🔥 Tendenze", "callback_data": f"browse:{category}:trending"}],
        [{"text": "🆕 Ultime uscite", "callback_data": f"browse:{category}:latest"}],
        [{"text": "🔎 Cerca", "callback_data": f"search:{category}"}],
        [{"text": "🏠 Menu", "callback_data": "home"}]
    ]
    send_message(chat_id, f"<b>{names[category]}</b>\n\nScegli un'opzione:", keyboard)


def normalize_tmdb(item, category):
    title = item.get("title") or item.get("name") or "Senza titolo"
    date = item.get("release_date") or item.get("first_air_date") or ""
    poster = item.get("poster_path")
    return {
        "type": category,
        "id": item.get("id"),
        "title": title,
        "year": date[:4],
        "vote": item.get("vote_average"),
        "overview": item.get("overview") or "",
        "poster": TMDB_IMG + poster if poster else None
    }


def normalize_anime(item):
    images = item.get("images") or {}
    jpg = images.get("jpg") or {}
    aired = item.get("aired") or {}
    prop = aired.get("prop") or {}
    date_from = prop.get("from") or {}
    return {
        "type": "anime",
        "id": item.get("mal_id"),
        "title": item.get("title") or "Senza titolo",
        "year": date_from.get("year") or "",
        "vote": item.get("score"),
        "overview": item.get("synopsis") or "",
        "poster": jpg.get("large_image_url"),
        "episodes": item.get("episodes"),
        "url": item.get("url")
    }


def catalog(category, mode):
    if category == "anime":
        if mode == "popular":
            data = jikan_get("/top/anime", {"filter": "bypopularity", "limit": 10})
        elif mode == "trending":
            data = jikan_get("/top/anime", {"filter": "airing", "limit": 10})
        else:
            data = jikan_get("/seasons/now", {"limit": 10})
        return [normalize_anime(x) for x in data.get("data", [])]

    endpoints = {
        "movie": {
            "popular": "/movie/popular",
            "trending": "/trending/movie/week",
            "latest": "/movie/now_playing"
        },
        "tv": {
            "popular": "/tv/popular",
            "trending": "/trending/tv/week",
            "latest": "/tv/on_the_air"
        }
    }
    data = tmdb_get(endpoints[category][mode])
    return [normalize_tmdb(x, category) for x in data.get("results", [])[:10]]


def search_tmdb(query, category):
    endpoint = "/search/movie" if category == "movie" else "/search/tv"
    data = tmdb_get(endpoint, {"query": query, "include_adult": "false"})
    return [normalize_tmdb(x, category) for x in data.get("results", [])[:6]]


def search_anime(query):
    data = jikan_get("/anime", {"q": query, "limit": 6, "sfw": "true"})
    return [normalize_anime(x) for x in data.get("data", [])]


def search_all(query, category):
    if category == "anime":
        return search_anime(query)
    if category in ("movie", "tv"):
        return search_tmdb(query, category)
    results = search_tmdb(query, "movie") + search_tmdb(query, "tv")
    results += search_anime(query)
    return results[:10]


def show_results(chat_id, results, query):
    if not results:
        send_message(chat_id, "😕 Nessun risultato trovato. Prova con un altro titolo.")
        return

    CACHE[str(chat_id)] = results
    icons = {"movie": "🎬", "tv": "📺", "anime": "🎌"}
    lines = [f"🔎 <b>{esc(query)}</b>\nSeleziona un risultato:"]
    keyboard = []

    for index, item in enumerate(results):
        icon = icons.get(item["type"], "🎞")
        year = f" ({esc(item.get('year'))})" if item.get("year") else ""
        vote = item.get("vote")
        rating = f" · ⭐ {esc(vote)}" if vote else ""
        lines.append(f"{index + 1}. {icon} <b>{esc(item['title'])}</b>{year}{rating}")
        keyboard.append([{
            "text": f"{icon} {item['title'][:45]}",
            "callback_data": f"detail:{index}"
        }])

    keyboard.append([{"text": "🏠 Menu", "callback_data": "home"}])
    send_message(chat_id, "\n".join(lines), keyboard)


def tmdb_details(item):
    category = item["type"]
    details = tmdb_get(f"/{category}/{item['id']}")
    if not details:
        return item, None

    title = details.get("title") or details.get("name") or item["title"]
    date = details.get("release_date") or details.get("first_air_date") or ""
    genres = ", ".join(x.get("name", "") for x in details.get("genres", []))
    overview = details.get("overview") or item.get("overview") or "Trama non disponibile."
    poster_path = details.get("poster_path")
    if poster_path:
        item["poster"] = TMDB_IMG + poster_path

    providers_data = tmdb_get(f"/{category}/{item['id']}/watch/providers")
    country = (providers_data.get("results") or {}).get("IT") or {}
    providers = []
    for group in ("flatrate", "free", "ads", "rent", "buy"):
        for provider in country.get(group, []):
            name = provider.get("provider_name")
            if name and name not in providers:
                providers.append(name)

    text = (
        f"🎬 <b>{esc(title)}</b>\n\n"
        f"📅 Anno: {esc(date[:4] or 'N/D')}\n"
        f"⭐ Voto: {esc(details.get('vote_average') or 'N/D')}\n"
        f"🎭 Generi: {esc(genres or 'N/D')}\n\n"
        f"📝 <b>Trama</b>\n{esc(overview[:650])}"
    )
    if providers:
        text += "\n\n📺 <b>Disponibilità indicata per l'Italia</b>\n" + esc(", ".join(providers[:8]))
        link = country.get("link")
        if link:
            text += f'\n\n<a href="{esc(link)}">Verifica disponibilità</a>'
    return item, text


def anime_details(item):
    data = jikan_get(f"/anime/{item['id']}/full").get("data") or {}
    if data:
        item = normalize_anime(data)
    genres = ", ".join(x.get("name", "") for x in data.get("genres", []))
    text = (
        f"🎌 <b>{esc(item['title'])}</b>\n\n"
        f"⭐ Voto: {esc(item.get('vote') or 'N/D')}\n"
        f"📺 Episodi: {esc(item.get('episodes') or 'N/D')}\n"
        f"🎭 Generi: {esc(genres or 'N/D')}\n\n"
        f"📝 <b>Trama</b>\n{esc((item.get('overview') or 'Trama non disponibile.')[:650])}"
    )
    if item.get("url"):
        text += f'\n\n<a href="{esc(item["url"])}">Scheda informativa</a>'
    return item, text


def show_detail(chat_id, item):
    if item["type"] == "anime":
        item, text = anime_details(item)
    else:
        item, text = tmdb_details(item)
        if not text:
            text = (
                f"🎞 <b>{esc(item['title'])}</b>\n\n"
                f"📅 Anno: {esc(item.get('year') or 'N/D')}\n"
                f"⭐ Voto: {esc(item.get('vote') or 'N/D')}\n"
                "Dettagli aggiuntivi non disponibili."
            )
    send_photo(chat_id, item.get("poster"), text)


def handle_callback(callback):
    chat_id = callback["message"]["chat"]["id"]
    data = callback.get("data", "")
    answer_callback(callback["id"])

    if data == "home":
        main_menu(chat_id)
    elif data == "trending" or data == "latest":
        mode = "trending" if data == "trending" else "latest"
        title = "🔥 Tendenze" if mode == "trending" else "🆕 Ultime uscite"
        keyboard = [
            [{"text": "🎬 Film", "callback_data": f"browse:movie:{mode}"}],
            [{"text": "📺 Serie TV", "callback_data": f"browse:tv:{mode}"}],
            [{"text": "🎌 Anime", "callback_data": f"browse:anime:{mode}"}],
            [{"text": "🏠 Menu", "callback_data": "home"}]
        ]
        send_message(chat_id, f"<b>{title}</b>\n\nScegli una categoria:", keyboard)
    elif data.startswith("cat:"):
        category_menu(chat_id, data.split(":")[1])
    elif data.startswith("browse:"):
        _, category, mode = data.split(":")
        show_results(chat_id, catalog(category, mode), f"{category} · {mode}")
    elif data.startswith("search:"):
        RICERCA_IN_ATTESA[str(chat_id)] = data.split(":")[1]
        send_message(chat_id, "🔎 Scrivi il titolo da cercare.")
    elif data.startswith("detail:"):
        try:
            index = int(data.split(":")[1])
            item = CACHE[str(chat_id)][index]
            show_detail(chat_id, item)
        except (KeyError, IndexError, ValueError):
            send_message(chat_id, "Risultato non più disponibile. Ripeti la ricerca.")


def handle_message(message):
    chat_id = message["chat"]["id"]
    text = (message.get("text") or "").strip()
    if not text:
        return

    category = None
    if text.startswith("/"):
        command, _, rest = text.partition(" ")
        command = command.split("@")[0].lower()
        if command in ("/start", "/menu"):
            main_menu(chat_id)
            return
        if command == "/help":
            send_message(chat_id, "Usa /start per aprire il menu.")
            return
        if command == "/film":
            category_menu(chat_id, "movie")
            return
        if command == "/serie":
            category_menu(chat_id, "tv")
            return
        if command == "/anime":
            category_menu(chat_id, "anime")
            return
        if command == "/cerca":
            category = "all"
            text = rest.strip()
            if not text:
                RICERCA_IN_ATTESA[str(chat_id)] = "all"
                send_message(chat_id, "Scrivi il titolo da cercare.")
                return
        else:
            return
    else:
        category = RICERCA_IN_ATTESA.pop(str(chat_id), "all")

    if len(text) < 2:
        send_message(chat_id, "Inserisci almeno due caratteri.")
        return

    show_results(chat_id, search_all(text[:100], category or "all"), text[:100])


def handle_update(update):
    if "callback_query" in update:
        handle_callback(update["callback_query"])
    elif "message" in update:
        handle_message(update["message"])


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as file:
            return json.load(file)
    except (OSError, ValueError):
        return {}


def save_state(offset):
    temp_file = STATE_FILE + ".tmp"
    try:
        with open(temp_file, "w", encoding="utf-8") as file:
            json.dump({"offset": offset}, file)
        os.replace(temp_file, STATE_FILE)
    except OSError as exc:
        print(f"State save error: {exc}")


def main():
    if not BOT_TOKEN:
        print("ERRORE: imposta il secret BOT_TOKEN.")
        return

    offset = int(load_state().get("offset", 0))
    # Questo bot usa long polling: elimina un eventuale webhook precedente.
    telegram("deleteWebhook", {"drop_pending_updates": "false"})

    deadline = time.time() + RUN_MINUTI * 60
    print("MEDIA CENTER avviato.")

    while time.time() < deadline:
        params = {
            "offset": offset,
            "timeout": 25,
            "allowed_updates": json.dumps(["message", "callback_query"])
        }
        url = (
            f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates?"
            + urllib.parse.urlencode(params)
        )
        updates = http_get(url, timeout=35)

        if not updates.get("ok"):
            time.sleep(3)
            continue

        for update in updates.get("result", []):
            offset = update["update_id"] + 1
            try:
                handle_update(update)
            except Exception as exc:
                print(f"Update error: {exc}")
            save_state(offset)

    save_state(offset)
    print("Ciclo terminato: GitHub Actions potrà riavviare il bot.")


if __name__ == "__main__":
    main()
