import os
import json
import hashlib
import html
import requests

API_URL = "https://fortnite-api.com/v2/news?language=ru"
STATE_FILE = "last_news.json"

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = os.getenv("CHAT_ID")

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

            raw_id = item.get("id") or (
                title + body
            )

            news_id = hashlib.sha256(
                str(raw_id).encode("utf-8")
            ).hexdigest()

            news_items.append({
                "id": news_id,
                "title": title,
                "body": body,
                "mode": mode.upper()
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

    message = (
        "🔥 <b>FORTNITE NEWS</b>\n\n"
        f"📰 <b>{title}</b>\n\n"
        f"{body[:3200]}\n\n"
        f"🎮 Режим: {news['mode']}\n"
        "📢 Новости Fortnite"
    )

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    response = requests.post(
        url,
        json={
            "chat_id": CHAT_ID,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": True
        },
        timeout=30
    )

    response.raise_for_status()

    result = response.json()
    if not result.get("ok"):
        raise RuntimeError("Telegram не подтвердил отправку")


def main():
    if not BOT_TOKEN or not CHAT_ID:
        raise RuntimeError("Не настроены BOT_TOKEN или CHAT_ID")

    news_items = get_news()

    if not news_items:
        print("Новости не найдены или API вернул пустой список.")
        return

    old_ids = load_state()
    known_ids = set(old_ids)

    new_items = [
        item for item in news_items
        if item["id"] not in known_ids
    ]

    # При первом запуске публикуем только одну
    # самую свежую новость, остальные запоминаем.
    if not old_ids:
        new_items = news_items[:1]

    # Отправляем от более старой к более новой.
    for item in reversed(new_items):
        send_message(item)
        known_ids.add(item["id"])
        print("Опубликовано:", item["title"])

    # Запоминаем все увиденные новости.
    for item in news_items:
        known_ids.add(item["id"])

    save_state(list(known_ids))
    print("Проверка завершена.")


if __name__ == "__main__":
    main()
