"""Optional Node 5 Telegram long-poll bot. CV bytes stay on the private API."""
import os
import time
import requests

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
API = "https://api.telegram.org/bot" + TOKEN + "/"
FILE_API = "https://api.telegram.org/file/bot" + TOKEN + "/"
CAREERHUB_API = os.getenv("CAREERHUB_API", "http://100.92.9.91:8888").rstrip("/")


def send(chat_id, message):
    requests.post(API + "sendMessage", json={"chat_id": chat_id, "text": message[:4000]}, timeout=20).raise_for_status()


def process(message):
    chat = message["chat"]["id"]
    document = message.get("document")
    if not document or not document.get("file_name", "").lower().endswith((".pdf", ".docx")):
        send(chat, "Gửi CV dạng PDF hoặc DOCX (tối đa 5 MB) để nhận gợi ý việc làm.")
        return
    if document.get("file_size", 0) > 5_000_000:
        send(chat, "CV vượt quá 5 MB.")
        return
    info = requests.get(API + "getFile", params={"file_id": document["file_id"]}, timeout=20).json()
    if not info.get("ok"):
        send(chat, "Không đọc được CV từ Telegram.")
        return
    file_url = FILE_API + info["result"]["file_path"]
    content = requests.get(file_url, timeout=30).content
    response = requests.post(CAREERHUB_API + "/api/match-cv", files={"file": (document["file_name"], content)}, timeout=120)
    data = response.json()
    if response.status_code != 200:
        send(chat, data.get("message") or data.get("error") or "Không thể phân tích CV.")
        return
    jobs = data.get("matched_jobs", [])
    score=data.get('score')
    lines = [f'Mức đáp ứng tiêu chí cao nhất: {score}%' if score is not None else 'Chưa có tin đủ liên quan để gợi ý.', data.get("advice", "")]
    for job in jobs:
        lines.append(f"• {job['title']} — {job['company']}\n{job['apply_url']}")
    send(chat, "\n\n".join(lines))


def main():
    offset = None
    while True:
        try:
            result = requests.get(API + "getUpdates", params={"offset": offset, "timeout": 25}, timeout=35).json()
            for item in result.get("result", []):
                offset = item["update_id"] + 1
                if "message" in item:
                    try:
                        process(item["message"])
                    except (requests.RequestException, ValueError, KeyError):
                        send(item["message"]["chat"]["id"], "Không thể xử lý CV lúc này.")
        except requests.RequestException:
            time.sleep(5)


if __name__ == "__main__":
    main()
