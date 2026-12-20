# DuChess — проектная документация (MVP)

Дата: 2026-03-11  
Проект: **DuChess** (`@DuuChess_bot`)  
Тип: Telegram Bot + Telegram Mini App (WebApp)

## 1. Краткое описание
DuChess — Telegram-бот для игры в шахматы с визуальным интерфейсом Mini App. Пользователь играет на интерактивной 2D-доске (стиль в духе Lichess/Chess.com), а не текстовыми ходами. Поддерживаются PvP по ссылке, матчмейкинг, игра против AI (3 уровня), шахматные часы, рейтинг Elo и сохранение партий.

## 2. Архитектура

### Компоненты
- **Telegram Bot (aiogram, long polling)** — команды, deep-link приглашения, уведомления, быстрые кнопки запуска Mini App.
- **Mini App Frontend (React + Vite + TS)** — доска, ходы, часы, нотация, кнопки действий, i18n.
- **Backend API (FastAPI)** — авторизация Telegram initData, игровая логика, REST + WebSocket, матчмейкинг, рейтинг.
- **Chess Engine/Rules (python-chess)** — валидация ходов, легальные ходы, FEN/PGN, окончание партии.
- **AI (Stockfish через python-chess engine)** — ходы AI с уровнями сложности.
- **PostgreSQL** — пользователи, партии, ходы, очередь матчмейкинга.
- **Nginx** — раздача frontend и proxy `/api`, `/ws` к backend.

### Поток данных (упрощённо)
1. Пользователь открывает бота и запускает Mini App.
2. Mini App отправляет `initData` в `/api/auth`.
3. Backend валидирует подпись initData (HMAC), создаёт/обновляет пользователя.
4. Mini App создаёт/открывает партию через REST.
5. Ходы отправляются в REST (`/api/games/{id}/move`), сервер валидирует и сохраняет.
6. WebSocket рассылает обновления состояния/часов клиентам.
7. Серверный тикер фиксирует флаг по времени.

## 3. Функциональность MVP

### Реализовано в коде
- Команды бота: `/start`, `/new`, `/games`, `/stats`, `/rating`, `/help`, `/settings`.
- Deep-link: `https://t.me/DuuChess_bot?start=duel_<uuid>` (присоединение к PvP партии).
- Режимы: PvP по ссылке, PvP матчмейкинг, AI (easy/medium/hard).
- Контроли времени: classic 15+10, rapid 10+5, blitz 3+2 (конфиг в `.env`).
- Шахматные часы (серверный источник истины) + отображение в Mini App.
- Валидация ходов на сервере (`python-chess`).
- Подсветка легальных ходов точками/кружками (на клиенте).
- Переворот доски для чёрных.
- Нотация ходов (SAN-список).
- Кнопки: Сдаться, Ничья, Отложить (скрыта для блица).
- Рейтинг Elo (classic/rapid/blitz поля в БД; таблица показывает classic и blitz).
- Сохранение состояния партий в PostgreSQL.

### Ограничения MVP / допущения
- Для полноценной работы Mini App нужен HTTPS-домен (Telegram требование).
- WebSocket-авторизация упрощена (основная защита — на REST через initData).
- Политика часов при выходе из Mini App для classic/rapid настраивается (`CLOCK_LEAVE_POLICY_CLASSIC`, дефолт `one_left_ticks`).
- Матчмейкинг FIFO (без сложного рейтингового окна в финальной версии этой сборки).
- Автотесты не добавлены (ручной тест-план ниже).

## 4. Схема БД (PostgreSQL)

### `users`
- `id` BIGSERIAL PK
- `telegram_id` BIGINT UNIQUE NOT NULL
- `username` TEXT NULL
- `first_name` TEXT NULL
- `language` VARCHAR(8) DEFAULT 'ru'
- `rating_classic` INT DEFAULT 1200
- `rating_rapid` INT DEFAULT 1200
- `rating_blitz` INT DEFAULT 1200
- `games_classic` INT DEFAULT 0
- `games_rapid` INT DEFAULT 0
- `games_blitz` INT DEFAULT 0
- `created_at` TIMESTAMPTZ

### `games`
- `id` UUID PK
- `white_id` BIGINT FK -> users.telegram_id (nullable)
- `black_id` BIGINT FK -> users.telegram_id (nullable)
- `ai_level` VARCHAR(16) NULL (`easy|medium|hard`)
- `mode` VARCHAR(16) (`pvp_link|pvp_match|ai`)
- `time_control` VARCHAR(16) (`classic|rapid|blitz`)
- `initial_seconds` INT
- `increment_seconds` INT
- `fen` TEXT
- `pgn` TEXT
- `status` VARCHAR(16) (`waiting|active|finished|aborted`)
- `result` VARCHAR(16) NULL (`white|black|draw`)
- `finish_reason` VARCHAR(32) NULL
- `turn` VARCHAR(8) (`white|black`)
- `white_time_ms` BIGINT
- `black_time_ms` BIGINT
- `last_move_at` TIMESTAMPTZ NULL
- `draw_offer_by` BIGINT NULL
- `white_left_at` TIMESTAMPTZ NULL
- `black_left_at` TIMESTAMPTZ NULL
- `created_at` TIMESTAMPTZ
- `finished_at` TIMESTAMPTZ NULL

### `moves`
- `id` BIGSERIAL PK
- `game_id` UUID FK -> games.id
- `ply` INT
- `uci` VARCHAR(16)
- `san` VARCHAR(16)
- `fen_after` TEXT
- `created_at` TIMESTAMPTZ

### `matchmaking_queue` (зарезервировано)
Таблица присутствует в модели, но текущая реализация матчмейкинга использует waiting-игры `pvp_match`.

## 5. API (REST)

Все запросы (кроме `/health`) требуют заголовок `X-Telegram-Init-Data` с валидным initData.

- `POST /api/auth` — валидация initData, upsert пользователя
- `GET /api/games/active` — активные/ожидающие партии пользователя
- `POST /api/games` — создать партию (`mode`, `time_control`, `ai_level?`, `color?`)
- `POST /api/games/{id}/join` — присоединиться к партии по ссылке
- `GET /api/games/{id}` — состояние партии
- `POST /api/games/{id}/move` — ход `{from,to,promotion?}`
- `POST /api/games/{id}/resign` — сдача
- `POST /api/games/{id}/draw` — предложить/принять ничью
- `POST /api/games/{id}/postpone` — отложить (запрещено для blitz)
- `POST /api/games/{id}/heartbeat` — presence + проверка часов/флага
- `POST /api/matchmaking/join` — подбор соперника / постановка в ожидание
- `POST /api/matchmaking/cancel` — отмена поиска
- `GET /api/rating?pool=classic|blitz|rapid` — рейтинг
- `GET /api/stats/me` — профиль/статистика
- `POST /api/settings/language?lang=ru|en` — язык

### WebSocket
- `WS /ws/games/{id}` — события `hello`, `game_update`, `clock`, `game_over`, `pong`

## 6. Основные сценарии

### PvP по диплинку
1. Игрок A создаёт партию (`/new` -> Пригласить друга).
2. Бот выдаёт ссылку `...start=duel_<uuid>`.
3. Игрок B открывает ссылку, бот/бэкенд привязывает второго игрока и активирует партию.
4. Оба открывают Mini App и играют в реальном времени.

### AI
1. Игрок выбирает AI, контроль времени и сложность.
2. Партия создаётся сразу активной.
3. После хода игрока backend делает ход Stockfish (или fallback random).

### Матчмейкинг
1. Игрок выбирает «Найти соперника» и контроль времени.
2. Если есть waiting-игра в этом пуле — присоединение и старт.
3. Иначе создаётся waiting-игра и ожидание соперника.

## 7. Деплой (Docker Compose)

### Требования
- VPS/Linux с Docker + Docker Compose
- Домен + HTTPS (для Telegram Mini App)
- Открытый порт 80/443 (в текущем compose проброшен 80)

### Шаги
1. Скопировать проект на сервер.
2. Создать `.env` из `.env.example` и заполнить:
   - `BOT_TOKEN`, `BOT_USERNAME`
   - `WEBAPP_URL`, `API_BASE_URL`
   - `POSTGRES_PASSWORD`, `SECRET_KEY`
3. Запустить:
   ```bash
   docker compose up -d --build
   ```
4. Проверить:
   ```bash
   docker compose ps
   curl http://localhost/health
   ```
5. Настроить HTTPS (reverse proxy/certbot) и домен в BotFather.

## 8. Безопасность (MVP)
- Проверка Telegram `initData` HMAC на backend.
- Серверная валидация ходов и очередности хода.
- UUID идентификаторы партий.
- Секреты только в `.env` (не в коде).
- CORS сейчас открыт широко (`*`) для MVP — сузить на прод-домене.

## 9. Ручной тест-план (чек-лист)
- [ ] `/start` показывает кнопку открытия Mini App
- [ ] Deep-link `duel_<uuid>` подключает второго игрока
- [ ] PvP партия: ходы синхронизируются, окончание фиксируется
- [ ] AI easy/medium/hard делает ход
- [ ] Матчмейкинг на двух аккаунтах создаёт одну активную партию
- [ ] Часы тикают и флаг завершает партию
- [ ] Блиц нельзя отложить
- [ ] Classic/Rapid можно отложить и продолжить через `/games`
- [ ] После рестарта контейнеров партия остаётся в БД
- [ ] `/rating` показывает classic и blitz
- [ ] Переключение RU/EN работает
