#!/bin/sh
set -e

# Start Telegram bot in background (long polling)
python /app/bot/main.py &

# Start FastAPI backend (serves /api, /ws, /health)
exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}
