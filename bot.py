
import os
import re
import json
import hashlib
import html
import requests
import xml.etree.ElementTree as ET

API_URL = "https://fortnite-api.com/v2/news?language=ru"
RSS_URL = "https://fortnitenews.com/rss/"
TRANSLATE_URL = "https://api.mymemory.translated.net/get"

STATE_FILE = "last_news.json"

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = os.getenv("CHAT_ID")

HEADERS = {
    "User-Agent": "FortniteNewsRU/1.0"
}


def make_id(value):
    return hashlib.sha256(
        str(value).encode("utf-8")
    ).hexdigest()


def clean_text(value):
    value = html.unescape(value or "")
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def valid_image(url):
    if not url:
        return None

    url = url.strip()

    if url.startswith("//"):
        url = "https:" + url

    if url.startswith(("https://", "http://")):
        return url

    return None


def get_image(item, mode_data=None):
    image = (
        item.get("image")
        or item.get("tileImage")
        or item.get("titleImage")
    )

    if not image and isinstance(item.get("images"), dict):
        images = item["images"]
        image = images.get("featured") or images.get("background")

    if not image and mode_data:
        image = mode_data.get("image")

    if isinstance(image, dict):
        image = image.get("url")

    return valid_image(image)


def translate_text(text):
    if not text:
        return text

    # MyMemory принимает до 500 байт за запрос.
    # Используем небольшие части для надёжности.
    chunks = [
        text[i:i + 180]
        for i in range(0, len(text), 180)
    ]

    translated = []

    for chunk in chunks:
        try:
            response = requests.get(
                TRANSLATE_URL,
                params={
                    "q": chunk,
                    "langpair": "en|ru"
                },
                headers=HEADERS,
                timeout=30
            )

            response.raise_for_status()

            result = response.json()
            value = result.get(
                "responseData", {}
            ).get("translatedText")

            if value:
                translated.append(html.unescape(value))
            else:
                translated.append(chunk)

        except Exception as error:
            print("Ошибка перевода:", error)
            translated.append(chunk)

    return " ".join(translated)


def get_fortnite_news():
    response = requests.get(
        API_URL,
        headers=HEADERS,
        timeout=30
    )
    response.raise_for_status()

    data = response.json().get("data", {})
    news_items = []

    for mode in ("br", "stw", "creative"):
        mode_data = data.get(mode) or {}

        for item in mode_data.get("motds", []):
            title = item.get("title") or item.get("tabTitle") or ""
            body = item.get("body") or ""

            if not title and not body:
                continue

            raw_id = item.get("id") or (title + body)

            news_items.append({
                "id": make_id(raw_id),
                "title": title,
                "body": body,
                "mode": mode.upper(),
                "image": get_image(item, mode_data),
                "source": "FORTNITE"
            })

    return news_items


def local_name(tag):
    return tag.split("}")[-1].lower()


def get_rss_image(item):
    # Ищем картинку в enclosure и media:content.
    for element in item.iter():
        name = local_name(element.tag)

        if name in ("enclosure", "content"):
            image = valid_image(element.attrib.get("url"))
            if image:
                return image

    # Ищем картинку в HTML описании статьи.
    for element in item.iter():
        if local_name(element.tag) in (
            "description", "encoded"
        ):
            value = element.text or ""

            match = re.search(
                r'<img[^>]+src=["\']([^"\']+)',
                value,
                re.IGNORECASE
            )

            if match:
                return valid_image(match.group(1))

    return None


def get_rss_news():
    response = requests.get(
        RSS_URL,
        headers=HEADERS,
        timeout=30
    )
    response.raise_for_status()

    root = ET.fromstring(response.content)
    news_items = []

    for item in root.iter():
        if local_name(item.tag) != "item":
            continue

        values = {}

        for element in item.iter():
            name = local_name(element.tag)

            if name in ("title", "description", "encoded", "link"):
                if element.text:
                    values[name] = element.text

        title = clean_text(values.get("title"))
        body = clean_text(
            values.get("encoded")
            or values.get("description")
        )

        link = values.get("link", "").strip()

        if not title:
            continue

        raw_id = link or (title + body)

        news_items.append({
            "id": "rss_" + make_id(raw_id),
            "title": translate_text(title),
            "body": translate_text(body[:2500]),
            "mode": "НОВОСТИ",
            "image": get_rss_image(item),
            "source": "FORTNITE NEWS",
            "link": link
        })

    return news_items


def load_state():
    if not os.path.exists(STATE_FILE):
        return {
            "ids": [],
            "rss_initialized": False
        }

    try:
        with open(STATE_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)

        # Поддержка старого формата last_news.json.
        if isinstance(data, list):
            return {
                "ids": data,
                "rss_initialized": False
            }

        if isinstance(data, dict):
            return {
                "ids": data.get("ids", []),
                "rss_initialized": data.get(
                    "rss_initialized", False
                )
            }

    except (json.JSONDecodeError, OSError):
        pass

    return {
        "ids": [],
        "rss_initialized": False
    }


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as file:
        json.dump({
            "ids": state["ids"][-500:],
            "rss_initialized": state["rss_initialized"]
        }, file, ensure_ascii=False)


def send_telegram(method, payload):
    url = (
        f"https://api.telegram.org/"
        f"bot{BOT_TOKEN}/{method}"
    )

    response = requests.post(
        url,
        json=payload,
        timeout=60
    )

    response.raise_for_status()

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(
            "Telegram: " + str(result)
        )

    return result


def send_long_text(text):
    # Telegram допускает до 4096 символов.
    for i in range(0, len(text), 3900):
        send_telegram("sendMessage", {
            "chat_id": CHAT_ID,
            "text": text[i:i + 3900],
            "disable_web_page_preview": True
        })


def send_news(news):
    title = html.escape(news["title"])
    body = html.escape(news["body"])

    caption = (
        "🔥 <b>FORTNITE NEWS RU</b>\n\n"
        f"📰 <b>{title}</b>\n\n"
        f"{body[:500]}\n\n"
        f"🎮 Раздел: {news['mode']}\n"
        f"🗞 Источник: {news['source']}\n"
        "📢 Все новости Fortnite на русском языке."
    )

    if news.get("link"):
        caption += (
            "\n\n🔗 "
            + html.escape(news["link"])
        )

    image = news.get("image")

    if image:
        try:
            send_telegram("sendPhoto", {
                "chat_id": CHAT_ID,
                "photo": image,
                "caption": caption[:1024],
                "parse_mode": "HTML"
            })

            print("Опубликовано с фото:", news["title"])

        except Exception as error:
            print("Не удалось отправить фото:", error)
            image = None

    if not image:
        send_telegram("sendMessage", {
            "chat_id": CHAT_ID,
            "text": caption,
            "parse_mode": "HTML",
            "disable_web_page_preview": True
        })

        print("Опубликовано текстом:", news["title"])

    if len(news["body"]) > 500:
        send_long_text(news["body"][500:3900])


def main():
    if not BOT_TOKEN or not CHAT_ID:
        raise RuntimeError(
            "Не настроены BOT_TOKEN или CHAT_ID"
        )

    state = load_state()
    known_ids = set(state["ids"])

    all_news = []

    try:
        api_news = get_fortnite_news()
        all_news.extend(api_news)
        print("Fortnite API:", len(api_news))
    except Exception as error:
        print("Ошибка Fortnite API:", error)

    rss_ok = False

    try:
        rss_news = get_rss_news()
        all_news.extend(rss_news)
        rss_ok = True
        print("RSS новости:", len(rss_news))
    except Exception as error:
        print("Ошибка RSS:", error)

    if not all_news:
        print("Новых данных получить не удалось.")
        return

    new_items = [
        item for item in all_news
        if item["id"] not in known_ids
    ]

    # При первом запуске RSS публикуем только
    # самую свежую статью, а старые запоминаем.
    if rss_ok and not state["rss_initialized"]:
        rss_items = [
            item for item in new_items
            if item["source"] == "FORTNITE NEWS"
        ]

        if rss_items:
            newest_rss = rss_items[0]

            for item in rss_items:
                known_ids.add(item["id"])

            new_items = [
                item for item in new_items
                if item["source"] != "FORTNITE NEWS"
            ]

            new_items.append(newest_rss)

        state["rss_initialized"] = True

    # При самом первом запуске API публикуем
    # только одну новость, остальные запоминаем.
    if not state["ids"] and not state["rss_initialized"]:
        new_items = new_items[:1]

    # Сначала более старые, потом новые.
    for item in reversed(new_items):
        try:
            send_news(item)
            known_ids.add(item["id"])
            state["ids"] = list(known_ids)
            save_state(state)

        except Exception as error:
            print("Ошибка публикации:", error)

    # Сохраняем все новости, уже известные API.
    # RSS-новости сохраняем после первой инициализации.
    for item in all_news:
        if item["source"] == "FORTNITE":
            known_ids.add(item["id"])

    state["ids"] = list(known_ids)
    save_state(state)

    print("Проверка завершена.")


if __name__ == "__main__":
    main()
import os
import re
import json
import hashlib
import html
import requests
import xml.etree.ElementTree as ET

API_URL = "https://fortnite-api.com/v2/news?language=ru"
RSS_URL = "https://fortnitenews.com/rss/"
TRANSLATE_URL = "https://api.mymemory.translated.net/get"

STATE_FILE = "last_news.json"

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = os.getenv("CHAT_ID")

HEADERS = {
    "User-Agent": "FortniteNewsRU/1.0"
}


def make_id(value):
    return hashlib.sha256(
        str(value).encode("utf-8")
    ).hexdigest()


def clean_text(value):
    value = html.unescape(value or "")
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def valid_image(url):
    if not url:
        return None

    url = url.strip()

    if url.startswith("//"):
        url = "https:" + url

    if url.startswith(("https://", "http://")):
        return url

    return None


def get_image(item, mode_data=None):
    image = (
        item.get("image")
        or item.get("tileImage")
        or item.get("titleImage")
    )

    if not image and isinstance(item.get("images"), dict):
        images = item["images"]
        image = images.get("featured") or images.get("background")

    if not image and mode_data:
        image = mode_data.get("image")

    if isinstance(image, dict):
        image = image.get("url")

    return valid_image(image)


def translate_text(text):
    if not text:
        return text

    # MyMemory принимает до 500 байт за запрос.
    # Используем небольшие части для надёжности.
    chunks = [
        text[i:i + 180]
        for i in range(0, len(text), 180)
    ]

    translated = []

    for chunk in chunks:
        try:
            response = requests.get(
                TRANSLATE_URL,
                params={
                    "q": chunk,
                    "langpair": "en|ru"
                },
                headers=HEADERS,
                timeout=30
            )

            response.raise_for_status()

            result = response.json()
            value = result.get(
                "responseData", {}
            ).get("translatedText")

            if value:
                translated.append(html.unescape(value))
            else:
                translated.append(chunk)

        except Exception as error:
            print("Ошибка перевода:", error)
            translated.append(chunk)

    return " ".join(translated)


def get_fortnite_news():
    response = requests.get(
        API_URL,
        headers=HEADERS,
        timeout=30
    )
    response.raise_for_status()

    data = response.json().get("data", {})
    news_items = []

    for mode in ("br", "stw", "creative"):
        mode_data = data.get(mode) or {}

        for item in mode_data.get("motds", []):
            title = item.get("title") or item.get("tabTitle") or ""
            body = item.get("body") or ""

            if not title and not body:
                continue

            raw_id = item.get("id") or (title + body)

            news_items.append({
                "id": make_id(raw_id),
                "title": title,
                "body": body,
                "mode": mode.upper(),
                "image": get_image(item, mode_data),
                "source": "FORTNITE"
            })

    return news_items


def local_name(tag):
    return tag.split("}")[-1].lower()


def get_rss_image(item):
    # Ищем картинку в enclosure и media:content.
    for element in item.iter():
        name = local_name(element.tag)

        if name in ("enclosure", "content"):
            image = valid_image(element.attrib.get("url"))
            if image:
                return image

    # Ищем картинку в HTML описании статьи.
    for element in item.iter():
        if local_name(element.tag) in (
            "description", "encoded"
        ):
            value = element.text or ""

            match = re.search(
                r'<img[^>]+src=["\']([^"\']+)',
                value,
                re.IGNORECASE
            )

            if match:
                return valid_image(match.group(1))

    return None


def get_rss_news():
    response = requests.get(
        RSS_URL,
        headers=HEADERS,
        timeout=30
    )
    response.raise_for_status()

    root = ET.fromstring(response.content)
    news_items = []

    for item in root.iter():
        if local_name(item.tag) != "item":
            continue

        values = {}

        for element in item.iter():
            name = local_name(element.tag)

            if name in ("title", "description", "encoded", "link"):
                if element.text:
                    values[name] = element.text

        title = clean_text(values.get("title"))
        body = clean_text(
            values.get("encoded")
            or values.get("description")
        )

        link = values.get("link", "").strip()

        if not title:
            continue

        raw_id = link or (title + body)

        news_items.append({
            "id": "rss_" + make_id(raw_id),
            "title": translate_text(title),
            "body": translate_text(body[:2500]),
            "mode": "НОВОСТИ",
            "image": get_rss_image(item),
            "source": "FORTNITE NEWS",
            "link": link
        })

    return news_items


def load_state():
    if not os.path.exists(STATE_FILE):
        return {
            "ids": [],
            "rss_initialized": False
        }

    try:
        with open(STATE_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)

        # Поддержка старого формата last_news.json.
        if isinstance(data, list):
            return {
                "ids": data,
                "rss_initialized": False
            }

        if isinstance(data, dict):
            return {
                "ids": data.get("ids", []),
                "rss_initialized": data.get(
                    "rss_initialized", False
                )
            }

    except (json.JSONDecodeError, OSError):
        pass

    return {
        "ids": [],
        "rss_initialized": False
    }


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as file:
        json.dump({
            "ids": state["ids"][-500:],
            "rss_initialized": state["rss_initialized"]
        }, file, ensure_ascii=False)


def send_telegram(method, payload):
    url = (
        f"https://api.telegram.org/"
        f"bot{BOT_TOKEN}/{method}"
    )

    response = requests.post(
        url,
        json=payload,
        timeout=60
    )

    response.raise_for_status()

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(
            "Telegram: " + str(result)
        )

    return result


def send_long_text(text):
    # Telegram допускает до 4096 символов.
    for i in range(0, len(text), 3900):
        send_telegram("sendMessage", {
            "chat_id": CHAT_ID,
            "text": text[i:i + 3900],
            "disable_web_page_preview": True
        })


def send_news(news):
    title = html.escape(news["title"])
    body = html.escape(news["body"])

    caption = (
        "🔥 <b>FORTNITE NEWS RU</b>\n\n"
        f"📰 <b>{title}</b>\n\n"
        f"{body[:500]}\n\n"
        f"🎮 Раздел: {news['mode']}\n"
        f"🗞 Источник: {news['source']}\n"
        "📢 Все новости Fortnite на русском языке."
    )

    if news.get("link"):
        caption += (
            "\n\n🔗 "
            + html.escape(news["link"])
        )

    image = news.get("image")

    if image:
        try:
            send_telegram("sendPhoto", {
                "chat_id": CHAT_ID,
                "photo": image,
                "caption": caption[:1024],
                "parse_mode": "HTML"
            })

            print("Опубликовано с фото:", news["title"])

        except Exception as error:
            print("Не удалось отправить фото:", error)
            image = None

    if not image:
        send_telegram("sendMessage", {
            "chat_id": CHAT_ID,
            "text": caption,
            "parse_mode": "HTML",
            "disable_web_page_preview": True
        })

        print("Опубликовано текстом:", news["title"])

    if len(news["body"]) > 500:
        send_long_text(news["body"][500:3900])


def main():
    if not BOT_TOKEN or not CHAT_ID:
        raise RuntimeError(
            "Не настроены BOT_TOKEN или CHAT_ID"
        )

    state = load_state()
    known_ids = set(state["ids"])

    all_news = []

    try:
        api_news = get_fortnite_news()
        all_news.extend(api_news)
        print("Fortnite API:", len(api_news))
    except Exception as error:
        print("Ошибка Fortnite API:", error)

    rss_ok = False

    try:
        rss_news = get_rss_news()
        all_news.extend(rss_news)
        rss_ok = True
        print("RSS новости:", len(rss_news))
    except Exception as error:
        print("Ошибка RSS:", error)

    if not all_news:
        print("Новых данных получить не удалось.")
        return

    new_items = [
        item for item in all_news
        if item["id"] not in known_ids
    ]

    # При первом запуске RSS публикуем только
    # самую свежую статью, а старые запоминаем.
    if rss_ok and not state["rss_initialized"]:
        rss_items = [
            item for item in new_items
            if item["source"] == "FORTNITE NEWS"
        ]

        if rss_items:
            newest_rss = rss_items[0]

            for item in rss_items:
                known_ids.add(item["id"])

            new_items = [
                item for item in new_items
                if item["source"] != "FORTNITE NEWS"
            ]

            new_items.append(newest_rss)

        state["rss_initialized"] = True

    # При самом первом запуске API публикуем
    # только одну новость, остальные запоминаем.
    if not state["ids"] and not state["rss_initialized"]:
        new_items = new_items[:1]

    # Сначала более старые, потом новые.
    for item in reversed(new_items):
        try:
            send_news(item)
            known_ids.add(item["id"])
            state["ids"] = list(known_ids)
            save_state(state)

        except Exception as error:
            print("Ошибка публикации:", error)

    # Сохраняем все новости, уже известные API.
    # RSS-новости сохраняем после первой инициализации.
    for item in all_news:
        if item["source"] == "FORTNITE":
            known_ids.add(item["id"])

    state["ids"] = list(known_ids)
    save_state(state)

    print("Проверка завершена.")


if __name__ == "__main__":
    main()
