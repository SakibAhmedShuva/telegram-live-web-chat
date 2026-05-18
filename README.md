# Telegram Live Chat Flask Test App

A Python Flask site with a bottom-right live chat widget. Website visitors send messages from the chat widget. You reply from Telegram, and your replies show inside the website chat.

## Folder structure

```txt
telegram-live-chat-flask/
├── app.py
├── requirements.txt
├── Procfile
├── render.yaml
├── .env
├── .env.example
├── templates/
│   └── index.html
├── static/
│   ├── css/
│   │   └── style.css
│   └── js/
│       └── chat.js
└── data/
```

## Telegram setup

1. Open Telegram and message `@BotFather`.
2. Run `/newbot` and copy your bot token.
3. Send any message to your new bot.
4. Open this URL in your browser, replacing the token:

```txt
https://api.telegram.org/botYOUR_BOT_TOKEN/getUpdates
```

5. Find your chat id in the JSON response at `message.chat.id`.

## Local setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`:

```env
TELEGRAM_BOT_TOKEN=your_bot_token_here
TELEGRAM_OWNER_CHAT_ID=your_chat_id_here
FLASK_SECRET_KEY=any_long_random_secret
```

Run locally:

```bash
python app.py
```

Open:

```txt
http://127.0.0.1:5000
```

## How to reply from Telegram

When a visitor sends a message, your bot sends you something like:

```txt
Website chat message
Session: 00000000-0000-0000-0000-000000000000
User: hello
```

Reply directly to that Telegram bot message.

You can also use:

```txt
/reply SESSION_ID your message here
```

Other commands:

```txt
/help
/sessions
```

## Deploy on Render

Push this folder to GitHub, then create a new Render Web Service.

Use these settings:

```txt
Build Command: pip install -r requirements.txt
Start Command: gunicorn app:app --workers 1 --threads 8 --timeout 120
```

Add these Render environment variables:

```env
APP_NAME=Telegram Live Chat Test
FLASK_SECRET_KEY=any_long_random_secret
TELEGRAM_BOT_TOKEN=your_bot_token_here
TELEGRAM_OWNER_CHAT_ID=your_chat_id_here
ENABLE_TELEGRAM_POLLING=true
CHAT_DB_PATH=data/chat.sqlite3
CHAT_POLL_SECONDS=2
MAX_MESSAGE_LENGTH=1500
```

## Notes

- This is a test app.
- It uses SQLite and Telegram long polling.
- Render free services can restart or sleep, so local SQLite chat history may not be permanent.
- Keep `--workers 1` in the Render start command so only one Telegram polling loop runs.
