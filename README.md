# DuChess

Telegram chess bot with a Mini App (WebApp) UI.

## What it includes
- Telegram bot (`aiogram`) for `/start`, `/new`, `/games`, `/stats`, `/rating`, `/help`, `/settings` and duel deep links.
- FastAPI backend for game logic, auth (`Telegram initData` validation), matchmaking, rating, and WebSocket updates.
- React + Vite Mini App with `react-chessboard` + `chess.js` (drag/tap moves, legal move dots, clocks, move list).
- PostgreSQL for persistent storage.
- Stockfish (in backend container) for AI levels.
- Nginx serving frontend and proxying `/api` and `/ws`.

## Quick start (VPS / local with Docker)
1. Copy env and set secrets:
   ```bash
   cp .env.example .env
   # edit .env: BOT_TOKEN, BOT_USERNAME, WEBAPP_URL, POSTGRES_PASSWORD, SECRET_KEY
   ```
2. Build and run:
   ```bash
   docker compose up -d --build
   ```
3. Open `http://YOUR_SERVER_IP/health` (should return `{"ok":true}`).

## Telegram setup (required for Mini App)
1. Create bot with `@BotFather` and get token (already in `.env` for this project draft).
2. Set bot domain / Mini App URL in BotFather:
   - `/setdomain` -> your HTTPS domain
   - `/newapp` or configure Web App URL to `https://YOUR_DOMAIN/`
3. Update `.env`:
   - `WEBAPP_URL=https://YOUR_DOMAIN`
   - `API_BASE_URL=https://YOUR_DOMAIN`

> Telegram Mini Apps require HTTPS. For local testing use a tunnel (ngrok/cloudflared) and set the HTTPS URL in BotFather.

## Local dev (without full Docker)
### Backend
```bash
cd backend
python -m venv .venv
.venv\Scripts\activate  # Windows
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### Frontend
```bash
cd frontend
npm install
npm run dev
```

### Bot
```bash
cd bot
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

## Project structure
- `backend/` - FastAPI app, game services, WS, DB models
- `bot/` - Telegram bot (aiogram)
- `frontend/` - React Mini App
- `nginx/` - reverse proxy config
- `docs/` - project documentation
- `docker-compose.yml` - full stack

## Notes / assumptions
- PostgreSQL is used (better fit for Linux/VPS/free tiers than SQL Server).
- Blitz games cannot be postponed; clocks keep ticking on server.
- Classic/Rapid postponement/leave behavior is configurable by `CLOCK_LEAVE_POLICY_CLASSIC` (`one_left_ticks` default).
- AI games do not affect rating. PvP games update Elo (classic/rapid/blitz pools).
- Minimal protection: server-side move validation, Telegram initData HMAC validation, UUID game IDs.

## Useful commands
```bash
docker compose logs -f backend
docker compose logs -f bot
docker compose restart backend bot
docker compose down
```
