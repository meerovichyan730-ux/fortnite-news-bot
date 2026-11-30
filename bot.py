
import os
import re
import requests
import html

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]

API_URL = "https://fortnite-api.com/v2/news?language=ru"
LAST_FILE = "last_news.txt"

def main():
    response = requests.get(API_URL, timeout=30)
    response.raise_for_status()
    data = response.json()["data"]

    news_list = data.get("br", {}).get("motds", [])

    if not news_list:
        print("Новости пока не найдены")
        return

    news = news_list[0]
    news_id = news.get("id") or news.get("title", "")

    old_id = ""
    if os.path.exists(LAST_FILE):
        old_id = open(LAST_FILE, encoding="utf-8").read().strip()

    if news_id == old_id:
        print("Новых новостей нет")
        return

    title = news.get("title", "Новости Fortnite")
    body = news.get("body", "")

    body = html.unescape(re.sub(r"<[^>]*>", "", body))

    message = (
        "🔥 FORTNITE NEWS\n\n"
        f"📢 {title}\n\n"
        f"{body[:3000]}\n\n"
        "🎮 Новости Fortnite"
    )

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    result = requests.post(
        url,
        json={
            "chat_id": CHAT_ID,
            "text": message
        },
        timeout=30
    )
    result.raise_for_status()

    with open(LAST_FILE, "w", encoding="utf-8") as file:
        file.write(str(news_id))

    print("Новость опубликована!")

if __name__ == "__main__":
    main()
