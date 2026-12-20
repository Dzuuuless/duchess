DuChess deploy (Render + Neon, simplified, no background clock ticker)

IMPORTANT
- Telegram Mini App needs HTTPS. Render gives HTTPS on *.onrender.com.
- The bot uses long polling (no webhook). That means the bot process must stay running.
- Render free web services sleep after inactivity. This will stop the bot/API. For stable 24/7 use a paid "always on" service or a small VPS.
- I disabled the background clock ticker for simplicity. Time/flag is applied on heartbeat/move/get.

A) Create free PostgreSQL (Neon)
1. Sign up at https://neon.tech and create a project (Postgres 16).
2. Copy the connection string (looks like: postgresql://user:pass@host/dbname?sslmode=require).
3. Keep it for Render env var DATABASE_URL (our backend auto-converts it to asyncpg format).

B) Push project to GitHub
1. Create a new GitHub repo (e.g. duchess).
2. In PowerShell on your PC:
   cd I:\prod
   git init
   git add .
   git commit -m "DuChess MVP"
   git branch -M main
   git remote add origin https://github.com/<YOU>/duchess.git
   git push -u origin main

C) Deploy on Render (single Docker service: backend + bot + frontend)
1. Sign up at https://render.com
2. New + -> Web Service -> Build and deploy from a Git repository -> select your repo.
3. Settings:
   - Name: duchess
   - Language/Runtime: Docker
   - Branch: main
   - Region: any
   - Root Directory: (leave empty)
   - Dockerfile Path: ./Dockerfile.render
   - Instance Type: Free (or Starter if you want no sleep)
4. Environment Variables (add these):
   - BOT_TOKEN = 9151954109:AAG6ydk00kC99xvRjIJrC6g40jTEHZFLpOw
   - BOT_USERNAME = DuuChess_bot
   - DATABASE_URL = (Neon connection string)
   - SECRET_KEY = (long random string)
   - WEBAPP_URL = https://<your-service>.onrender.com
   - API_BASE_URL = https://<your-service>.onrender.com
   - ENV = prod
   - STOCKFISH_PATH = /usr/games/stockfish
   (optional time controls)
   - TC_CLASSIC_INITIAL=900
   - TC_CLASSIC_INCREMENT=10
   - TC_RAPID_INITIAL=600
   - TC_RAPID_INCREMENT=5
   - TC_BLITZ_INITIAL=180
   - TC_BLITZ_INCREMENT=2
5. Click Create Web Service and wait for build/deploy.
6. Open: https://<your-service>.onrender.com/health  -> should return {"ok":true}

D) Connect Telegram Mini App (BotFather)
1. Open @BotFather in Telegram.
2. /mybots -> DuuChess_bot -> Bot Settings -> Menu Button (or Configure Mini App / Web App) -> set URL:
   https://<your-service>.onrender.com/
3. Also run /setdomain and set: <your-service>.onrender.com
4. Make sure WEBAPP_URL in Render env is the same HTTPS URL, then redeploy if you changed it.

E) Test
1. Open @DuuChess_bot and send /start -> press "Open DuChess".
2. Create AI game (/new) and make a few moves.
3. PvP: /new -> Invite friend -> send link to a second Telegram account.
4. Matchmaking: two accounts press matchmaking with same time control.

F) If using Render Free (sleep issue)
- Because free instance sleeps, bot may stop responding after inactivity.
- Quick workaround: add UptimeRobot monitor pinging https://<your-service>.onrender.com/health every 5 minutes.
- This keeps web service awake most of the time, but free tier can still be limited. For reliable bot+clocks use an always-on VM or paid instance.

Troubleshooting
- Render logs: Dashboard -> your service -> Logs
- DB errors: check DATABASE_URL (must be Neon URL), SSL required by Neon
- Mini App opens blank: check WEBAPP_URL/API_BASE_URL and that /health works over HTTPS
