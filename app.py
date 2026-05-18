import json
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

load_dotenv()

APP_NAME = os.getenv("APP_NAME", "Telegram Live Chat Test")
FLASK_SECRET_KEY = os.getenv("FLASK_SECRET_KEY", "change-this-secret-key")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_OWNER_CHAT_ID = os.getenv("TELEGRAM_OWNER_CHAT_ID", "").strip()
ENABLE_TELEGRAM_POLLING = os.getenv("ENABLE_TELEGRAM_POLLING", "true").lower() == "true"
CHAT_DB_PATH = os.getenv("CHAT_DB_PATH", "data/chat.sqlite3")
CHAT_POLL_SECONDS = int(os.getenv("CHAT_POLL_SECONDS", "2"))
MAX_MESSAGE_LENGTH = int(os.getenv("MAX_MESSAGE_LENGTH", "1500"))

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(CHAT_DB_PATH)
if not DB_PATH.is_absolute():
    DB_PATH = BASE_DIR / DB_PATH
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.config["SECRET_KEY"] = FLASK_SECRET_KEY

_poller_started = False
_poller_lock = threading.Lock()


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db_connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db_connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_sessions (
                id TEXT PRIMARY KEY,
                visitor_name TEXT,
                visitor_email TEXT,
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                sender TEXT NOT NULL,
                message TEXT NOT NULL,
                telegram_message_id INTEGER,
                created_at TEXT NOT NULL,
                FOREIGN KEY(session_id) REFERENCES chat_sessions(id)
            )
            """
        )
        conn.commit()


def create_session(visitor_name="Guest", visitor_email=""):
    session_id = str(uuid.uuid4())
    stamp = now_iso()
    with db_connect() as conn:
        conn.execute(
            """
            INSERT INTO chat_sessions (id, visitor_name, visitor_email, status, created_at, updated_at)
            VALUES (?, ?, ?, 'open', ?, ?)
            """,
            (session_id, visitor_name.strip() or "Guest", visitor_email.strip(), stamp, stamp),
        )
        conn.commit()
    send_telegram_message(
        "🟢 New website chat started\n"
        f"Session: {session_id}\n"
        f"Name: {visitor_name.strip() or 'Guest'}\n"
        f"Email: {visitor_email.strip() or '-'}\n\n"
        "Reply to any bot message that contains this Session line, or use:\n"
        f"/reply {session_id} your message"
    )
    return session_id


def session_exists(session_id):
    if not session_id:
        return False
    with db_connect() as conn:
        row = conn.execute("SELECT id FROM chat_sessions WHERE id = ?", (session_id,)).fetchone()
        return row is not None


def touch_session(session_id):
    with db_connect() as conn:
        conn.execute(
            "UPDATE chat_sessions SET updated_at = ? WHERE id = ?",
            (now_iso(), session_id),
        )
        conn.commit()


def save_message(session_id, sender, message, telegram_message_id=None):
    stamp = now_iso()
    with db_connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, message, telegram_message_id, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, sender, message, telegram_message_id, stamp),
        )
        conn.execute(
            "UPDATE chat_sessions SET updated_at = ? WHERE id = ?",
            (stamp, session_id),
        )
        conn.commit()
        return cursor.lastrowid


def get_messages(session_id, after_id=0):
    with db_connect() as conn:
        rows = conn.execute(
            """
            SELECT id, sender, message, created_at
            FROM chat_messages
            WHERE session_id = ? AND id > ?
            ORDER BY id ASC
            """,
            (session_id, after_id),
        ).fetchall()
        return [dict(row) for row in rows]


def get_recent_sessions(limit=10):
    with db_connect() as conn:
        rows = conn.execute(
            """
            SELECT id, visitor_name, visitor_email, status, created_at, updated_at
            FROM chat_sessions
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]


def send_telegram_message(text):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_OWNER_CHAT_ID:
        return None
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        response = requests.post(
            url,
            json={
                "chat_id": TELEGRAM_OWNER_CHAT_ID,
                "text": text,
                "disable_web_page_preview": True,
            },
            timeout=15,
        )
        response.raise_for_status()
        data = response.json()
        if data.get("ok"):
            return data.get("result", {}).get("message_id")
    except requests.RequestException as exc:
        app.logger.warning("Telegram send failed: %s", exc)
    return None


def extract_session_id_from_text(text):
    if not text:
        return None
    match = re.search(
        r"Session:\s*([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})",
        text,
    )
    if match:
        return match.group(1)
    return None


def handle_owner_message(message):
    chat = message.get("chat", {})
    from_user = message.get("from", {})
    chat_id = str(chat.get("id", ""))
    from_id = str(from_user.get("id", ""))

    if TELEGRAM_OWNER_CHAT_ID not in {chat_id, from_id}:
        return

    text = (message.get("text") or "").strip()
    if not text:
        return

    if text.startswith("/help"):
        send_telegram_message(
            "Commands:\n"
            "/sessions - show latest chat sessions\n"
            "/reply SESSION_ID your message - reply to a visitor\n\n"
            "Fastest way: reply directly to a Telegram message that has a Session line."
        )
        return

    if text.startswith("/sessions"):
        sessions = get_recent_sessions()
        if not sessions:
            send_telegram_message("No chat sessions yet.")
            return
        lines = ["Latest sessions:"]
        for item in sessions:
            lines.append(
                f"- {item['id']} | {item['visitor_name'] or 'Guest'} | {item['status']} | {item['updated_at']}"
            )
        send_telegram_message("\n".join(lines))
        return

    command_match = re.match(r"^/reply\s+(\S+)\s+([\s\S]+)$", text)
    if command_match:
        session_id = command_match.group(1).strip()
        reply_text = command_match.group(2).strip()
        if not session_exists(session_id):
            send_telegram_message(f"Session not found: {session_id}")
            return
        save_message(session_id, "owner", reply_text, message.get("message_id"))
        send_telegram_message(f"✅ Reply sent\nSession: {session_id}")
        return

    reply_to = message.get("reply_to_message") or {}
    original_text = reply_to.get("text") or reply_to.get("caption") or ""
    session_id = extract_session_id_from_text(original_text)
    if session_id and session_exists(session_id):
        save_message(session_id, "owner", text, message.get("message_id"))
        send_telegram_message(f"✅ Reply sent\nSession: {session_id}")
        return

    send_telegram_message(
        "I could not find which website chat to reply to.\n\n"
        "Reply to a bot message that contains a Session line, or use:\n"
        "/reply SESSION_ID your message"
    )


def telegram_polling_loop():
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_OWNER_CHAT_ID:
        app.logger.info("Telegram polling disabled because token/chat id is missing.")
        return

    offset = None
    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates"
    app.logger.info("Telegram polling started.")

    while True:
        try:
            response = requests.get(
                api_url,
                params={"offset": offset, "timeout": 25, "allowed_updates": json.dumps(["message"])},
                timeout=35,
            )
            response.raise_for_status()
            payload = response.json()
            if payload.get("ok"):
                for update in payload.get("result", []):
                    offset = update["update_id"] + 1
                    if "message" in update:
                        handle_owner_message(update["message"])
        except Exception as exc:
            app.logger.warning("Telegram polling error: %s", exc)
            time.sleep(5)


def start_telegram_poller_once():
    global _poller_started
    if not ENABLE_TELEGRAM_POLLING:
        return
    with _poller_lock:
        if _poller_started:
            return
        _poller_started = True
        thread = threading.Thread(target=telegram_polling_loop, daemon=True)
        thread.start()


@app.route("/")
def home():
    return render_template(
        "index.html",
        app_name=APP_NAME,
        chat_poll_seconds=CHAT_POLL_SECONDS,
    )


@app.route("/healthz")
def healthz():
    return jsonify({"ok": True, "app": APP_NAME})


@app.route("/api/chat/start", methods=["POST"])
def api_chat_start():
    data = request.get_json(silent=True) or {}
    visitor_name = str(data.get("name", "Guest"))[:80]
    visitor_email = str(data.get("email", ""))[:120]
    session_id = create_session(visitor_name, visitor_email)
    save_message(
        session_id,
        "system",
        "Chat started. Send a message and the site owner can reply from Telegram.",
    )
    return jsonify({"ok": True, "session_id": session_id})


@app.route("/api/chat/send", methods=["POST"])
def api_chat_send():
    data = request.get_json(silent=True) or {}
    session_id = str(data.get("session_id", "")).strip()
    visitor_name = str(data.get("name", "Guest"))[:80]
    visitor_email = str(data.get("email", ""))[:120]
    message = str(data.get("message", "")).strip()

    if not message:
        return jsonify({"ok": False, "error": "Message is required."}), 400

    if len(message) > MAX_MESSAGE_LENGTH:
        return jsonify({"ok": False, "error": f"Message is too long. Max {MAX_MESSAGE_LENGTH} characters."}), 400

    if not session_exists(session_id):
        session_id = create_session(visitor_name, visitor_email)

    message_id = save_message(session_id, "user", message)
    telegram_message_id = send_telegram_message(
        "💬 Website chat message\n"
        f"Session: {session_id}\n"
        f"Name: {visitor_name.strip() or 'Guest'}\n"
        f"Email: {visitor_email.strip() or '-'}\n\n"
        f"User: {message}\n\n"
        "Reply directly to this Telegram message, or use:\n"
        f"/reply {session_id} your message"
    )

    return jsonify(
        {
            "ok": True,
            "session_id": session_id,
            "message_id": message_id,
            "telegram_message_id": telegram_message_id,
        }
    )


@app.route("/api/chat/messages")
def api_chat_messages():
    session_id = request.args.get("session_id", "").strip()
    after_id = request.args.get("after_id", "0").strip()

    try:
        after_id_int = int(after_id)
    except ValueError:
        after_id_int = 0

    if not session_exists(session_id):
        return jsonify({"ok": False, "error": "Session not found."}), 404

    touch_session(session_id)
    return jsonify({"ok": True, "messages": get_messages(session_id, after_id_int)})


@app.route("/api/chat/reset", methods=["POST"])
def api_chat_reset():
    data = request.get_json(silent=True) or {}
    session_id = str(data.get("session_id", "")).strip()
    if session_exists(session_id):
        save_message(session_id, "system", "Visitor ended this chat.")
        with db_connect() as conn:
            conn.execute("UPDATE chat_sessions SET status = 'closed', updated_at = ? WHERE id = ?", (now_iso(), session_id))
            conn.commit()
    return jsonify({"ok": True})


init_db()
start_telegram_poller_once()

if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=os.getenv("FLASK_DEBUG", "false").lower() == "true")
