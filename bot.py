
import os
import json
import hashlib
import html
import requests

API_URL = "https://fortnite-api.com/v2/news?language=ru"
STATE_FILE = "last_news.json"

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = os.getenv("CHAT_ID")


def get_image(item, mode_data):
    # Сначала ищем изображение самой новости.
    image = (
        item.get("image")
        or item.get("tileImage")
        or item.get("titleImage")
    )

    # Затем пробуем изображения из массива images.
    if not image and isinstance(item.get("images"), dict):
        images = item["images"]
        image = images.get("featured") or images.get("background")

    # Если у новости нет картинки, используем общую
    # картинку соответствующего режима.
    if not image:
        image = mode_data.get("image")

    if isinstance(image, dict):
        image = image.get("url")

    return image if isinstance(image, str) and image.startswith("https://") else None


def get_news():
    response = requests.get(API_URL, timeout=30)
    response.raise_for_status()

    data = response.json().get("data", {})
    news_items = []

    for mode in ("br", "stw", "creative"):
        mode_data = data.get(mode) or {}
        motds = mode_data.get("motds", [])

        for item in motds:
            title = item.get("title") or item.get("tabTitle") or ""
            body = item.get("body") or ""

            if not title and not body:
                continue

            raw_id = item.get("id") or (title + body)

            news_id = hashlib.sha256(
                str(raw_id).encode("utf-8")
            ).hexdigest()

            news_items.append({
                "id": news_id,
                "title": title,
                "body": body,
                "mode": mode.upper(),
                "image": get_image(item, mode_data)
            })

    return news_items


def load_state():
    if not os.path.exists(STATE_FILE):
        return []

    try:
        with open(STATE_FILE, "r", encoding="utf-8") as file:
            return json.load(file)
    except (json.JSONDecodeError, OSError):
        return []


def save_state(ids):
    with open(STATE_FILE, "w", encoding="utf-8") as file:
        json.dump(ids[-300:], file, ensure_ascii=False)


def send_message(news):
    title = html.escape(news["title"])
    body = html.escape(news["body"])

    caption = (
        "🔥 <b>FORTNITE NEWS</b>\n\n"
        f"📰 <b>{title}</b>\n\n"
        f"{body[:700]}\n\n"
        f"🎮 Режим: {news['mode']}\n"
        "📢 Новости Fortnite"
    )

    if news["image"]:
        url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"

        response = requests.post(
            url,
            json={
                "chat_id": CHAT_ID,
                "photo": news["image"],
                "caption": caption,
                "parse_mode": "HTML"
            },
            timeout=60
        )

        response.raise_for_status()

        result = response.json()
        if not result.get("ok"):
            raise RuntimeError("Telegram не подтвердил отправку фото")

        print("Опубликовано с фотографией:", news["title"])

        # Если текст слишком длинный, отправляем остаток отдельно.
        if len(news["body"]) > 700:
            extra = html.escape(news["body"][700:3200])

            requests.post(
                f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                json={
                    "chat_id": CHAT_ID,
                    "text": extra,
                    "parse_mode": "HTML"
                },
                timeout=30
            ).raise_for_status()

    else:
        print("Внимание: у новости нет доступного изображения.")

        # Если API не предоставил картинку, отправляем текст,
        # чтобы не потерять новость.
        response = requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={
                "chat_id": CHAT_ID,
                "text": caption,
                "parse_mode": "HTML"
            },
            timeout=30
        )

        response.raise_for_status()


def main():
    if not BOT_TOKEN or not CHAT_ID:
        raise RuntimeError("Не настроены BOT_TOKEN или CHAT_ID")

    news_items = get_news()

    if not news_items:
        print("Новости не найдены.")
        return

    old_ids = load_state()
    known_ids = set(old_ids)

    new_items = [
        item for item in news_items
        if item["id"] not in known_ids
    ]

    if not old_ids:
        new_items = news_items[:1]

    for item in reversed(new_items):
        send_message(item)
        known_ids.add(item["id"])
        print("Опубликовано:", item["title"])

    for item in news_items:
        known_ids.add(item["id"])

    save_state(list(known_ids))
    print("Проверка завершена.")


if __name__ == "__main__":
    main()
