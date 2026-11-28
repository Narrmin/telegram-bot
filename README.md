# Telegram Bot

A modular, asynchronous Telegram bot built with **aiogram 3** and the **Google Gemini API**. It moderates group chats with AI, answers questions, and offers several utility and entertainment features.

## Features

- **AI chat:** `/ai <question>` sends your question to Gemini and replies with the answer.
- **AI moderation:** analyzes group messages and takes action against abusive or insulting users (mute duration is configurable).
- **Document protection:** AI analysis of photos to help protect identity documents shared in chats.
- **Link downloader:** downloads videos from links with `yt-dlp` and re-uploads them to the chat.
- **Join requests:** group join requests are reviewed by an admin, and other admins are notified by direct message.
- **Daily summary:** an automatic summary is sent every day at a scheduled time (default 23:00).
- **Fun commands:** `/fal` (fortune) and `/oyun` (game).
- **Owner-only commands:** hidden admin commands such as `/log`.
- **Reliability:** automatic reconnect on network errors and UTF-8 logging.

## Tech Stack

Python · aiogram 3 · Google Gemini API (`google-genai`) · SQLite (`aiosqlite`) · APScheduler · yt-dlp · python-dotenv

## Project Structure

```
bot.py            # Entry point: registers routers, scheduler, polling with auto-reconnect
config.py         # Loads settings from environment variables
handlers/         # Command and message handlers (ai_chat, moderation, game, ...)
services/         # Background services (e.g. daily summary)
database/         # Database setup
requirements.txt
.env.example
```

## Setup

1. Clone the repository:
   ```bash
   git clone https://github.com/Narrmin/telegram-bot.git
   cd telegram-bot
   ```
2. (Optional) Create a virtual environment:
   ```bash
   python -m venv venv
   source venv/bin/activate   # Windows: venv\Scripts\activate
   ```
3. Install the dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. Create a bot with [@BotFather](https://t.me/BotFather) and copy its token.
5. Get a Gemini API key from [Google AI Studio](https://aistudio.google.com/).
6. Copy `.env.example` to `.env` and fill in your values:
   ```env
   BOT_TOKEN=your-telegram-bot-token
   OWNER_ID=your-telegram-user-id
   GEMINI_API_KEY=your-gemini-api-key
   MUTE_DURATION_MINUTES=15
   SUMMARY_HOUR=23
   SUMMARY_MINUTE=0
   ```
7. Run the bot:
   ```bash
   python bot.py
   ```

To use moderation, add the bot to a group and make it an **administrator** with permission to restrict users.

## Configuration

| Variable | Description | Default |
|----------|-------------|---------|
| `BOT_TOKEN` | Telegram bot token from @BotFather | required |
| `OWNER_ID` | Telegram user ID of the bot owner | `0` |
| `GEMINI_API_KEY` | Google Gemini API key | required |
| `MUTE_DURATION_MINUTES` | Mute length applied by moderation | `15` |
| `SUMMARY_HOUR` / `SUMMARY_MINUTE` | Time of the daily summary | `23` / `0` |

## Security

Secrets are loaded from a `.env` file, which is excluded from Git by `.gitignore`. Never commit your bot token or API key.

## Author

Narmin Nuhbalazade · [GitHub](https://github.com/Narrmin)
