from __future__ import annotations
import asyncio
import logging
import os
import uuid

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart, Command, CommandObject
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo, CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy import select

# Reuse backend models by path import when running in monorepo container
import sys
sys.path.append('/app/backend')

from app.core.config import settings  # type: ignore
from app.models.models import User, Game  # type: ignore
from app.services.chess_service import START_FEN  # type: ignore
from app.services.game_service import utcnow  # type: ignore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("duchess-bot")

router = Router()

engine = create_async_engine(settings.database_url, echo=False, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


def t(lang: str, ru: str, en: str) -> str:
    return ru if lang == "ru" else en


def webapp_kb(lang: str, url: str, text_ru: str = "Открыть DuChess", text_en: str = "Open DuChess") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t(lang, text_ru, text_en), web_app=WebAppInfo(url=url))]])


async def get_or_create_user(session: AsyncSession, tg_id: int, username: str | None, first_name: str | None, lang_code: str | None) -> User:
    res = await session.execute(select(User).where(User.telegram_id == tg_id))
    user = res.scalar_one_or_none()
    if user:
        user.username = username
        user.first_name = first_name
        return user
    lang = "ru"
    if lang_code and lang_code.lower().startswith("en"):
        lang = "en"
    user = User(telegram_id=tg_id, username=username, first_name=first_name, language=lang)
    session.add(user)
    await session.flush()
    return user


@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, bot: Bot):
    payload = (command.args or "").strip()
    async with SessionLocal() as session:
        user = await get_or_create_user(session, message.from_user.id, message.from_user.username, message.from_user.first_name, message.from_user.language_code)
        lang = user.language
        # Deep link: duel_<uuid>
        if payload.startswith("duel_"):
            game_id_str = payload.replace("duel_", "", 1)
            try:
                game_uuid = uuid.UUID(game_id_str)
            except ValueError:
                await message.answer(t(lang, "Некорректная ссылка на партию.", "Invalid game link."))
                return
            res = await session.execute(select(Game).where(Game.id == game_uuid))
            game = res.scalar_one_or_none()
            if not game:
                await message.answer(t(lang, "Партия не найдена.", "Game not found."))
                return
            if game.status == "waiting" and game.white_id != user.telegram_id and game.black_id is None:
                game.black_id = user.telegram_id
                game.status = "active"
                game.last_move_at = utcnow()
                await session.commit()
                # Notify creator
                try:
                    await bot.send_message(game.white_id, t(lang, "Соперник присоединился! Партия началась.", "Opponent joined! Game started."),
                                           reply_markup=webapp_kb(lang, f"{settings.webapp_url}/?game={game.id}", "Открыть партию", "Open game"))
                except Exception:
                    pass
                await message.answer(t(lang, "Вы присоединились к партии. Откройте Mini App.", "You joined the game. Open the Mini App."),
                                     reply_markup=webapp_kb(lang, f"{settings.webapp_url}/?game={game.id}", "Открыть партию", "Open game"))
                return
            elif game.status == "waiting" and game.black_id != user.telegram_id and game.white_id is None:
                game.white_id = user.telegram_id
                game.status = "active"
                game.last_move_at = utcnow()
                await session.commit()
                await message.answer(t(lang, "Вы присоединились к партии.", "You joined the game."),
                                     reply_markup=webapp_kb(lang, f"{settings.webapp_url}/?game={game.id}", "Открыть партию", "Open game"))
                return
            else:
                # just open
                await session.commit()
                await message.answer(t(lang, "Открываю партию.", "Opening game."),
                                     reply_markup=webapp_kb(lang, f"{settings.webapp_url}/?game={game.id}", "Открыть партию", "Open game"))
                return

        await session.commit()
        text = t(lang,
                 "♟️ <b>DuChess</b>\n\nИграйте в шахматы прямо в Telegram: с другом, в матчмейкинге или против AI.\n\nНажмите кнопку ниже, чтобы открыть Mini App.",
                 "♟️ <b>DuChess</b>\n\nPlay chess right in Telegram: with a friend, via matchmaking, or against AI.\n\nPress the button below to open the Mini App.")
        await message.answer(text, reply_markup=webapp_kb(lang, settings.webapp_url))


@router.message(Command("new"))
async def cmd_new(message: Message):
    async with SessionLocal() as session:
        user = await get_or_create_user(session, message.from_user.id, message.from_user.username, message.from_user.first_name, message.from_user.language_code)
        lang = user.language
        await session.commit()
    # Mode selection (Mini App handles actual creation; bot gives quick actions)
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "🤖 Против AI", "🤖 Vs AI"), callback_data="new:ai")
    kb.button(text=t(lang, "🔗 Пригласить друга", "🔗 Invite a friend"), callback_data="new:link")
    kb.button(text=t(lang, "🎯 Матчмейкинг", "🎯 Matchmaking"), callback_data="new:match")
    kb.button(text=t(lang, "Открыть Mini App", "Open Mini App"), web_app=WebAppInfo(url=settings.webapp_url))
    kb.adjust(1)
    await message.answer(t(lang, "Выберите режим игры:", "Choose game mode:"), reply_markup=kb.as_markup())


@router.callback_query(F.data.startswith("new:"))
async def on_new_mode(cb: CallbackQuery):
    mode = cb.data.split(":", 1)[1]
    async with SessionLocal() as session:
        user = await get_or_create_user(session, cb.from_user.id, cb.from_user.username, cb.from_user.first_name, cb.from_user.language_code)
        lang = user.language
        await session.commit()
    # ask time control
    kb = InlineKeyboardBuilder()
    for tc, label_ru, label_en in [("classic", "Классика 15+10", "Classic 15+10"), ("rapid", "Рапид 10+5", "Rapid 10+5"), ("blitz", "Блиц 3+2", "Blitz 3+2")]:
        kb.button(text=t(lang, label_ru, label_en), callback_data=f"tc:{mode}:{tc}")
    kb.adjust(1)
    await cb.message.edit_text(t(lang, "Выберите контроль времени:", "Choose time control:"), reply_markup=kb.as_markup())
    await cb.answer()


@router.callback_query(F.data.startswith("tc:"))
async def on_time_control(cb: CallbackQuery, bot: Bot):
    _, mode, tc = cb.data.split(":")
    async with SessionLocal() as session:
        user = await get_or_create_user(session, cb.from_user.id, cb.from_user.username, cb.from_user.first_name, cb.from_user.language_code)
        lang = user.language
        # map TC
        tc_map = {
            "classic": (settings.tc_classic_initial, settings.tc_classic_increment),
            "rapid": (settings.tc_rapid_initial, settings.tc_rapid_increment),
            "blitz": (settings.tc_blitz_initial, settings.tc_blitz_increment),
        }
        initial, inc = tc_map[tc]
        initial_ms = initial * 1000

        if mode == "ai":
            # ask difficulty
            kb = InlineKeyboardBuilder()
            for lvl, ru, en in [("easy", "Лёгкий", "Easy"), ("medium", "Средний", "Medium"), ("hard", "Сложный", "Hard")]:
                kb.button(text=t(lang, ru, en), callback_data=f"ai:{tc}:{lvl}")
            kb.adjust(1)
            await session.commit()
            await cb.message.edit_text(t(lang, "Выберите сложность AI:", "Choose AI difficulty:"), reply_markup=kb.as_markup())
            await cb.answer()
            return

        if mode == "link":
            game = Game(
                id=uuid.uuid4(),
                white_id=user.telegram_id,
                black_id=None,
                mode="pvp_link",
                time_control=tc,
                initial_seconds=initial,
                increment_seconds=inc,
                fen=START_FEN,
                pgn="",
                status="waiting",
                turn="white",
                white_time_ms=initial_ms,
                black_time_ms=initial_ms,
            )
            session.add(game)
            await session.commit()
            link = f"https://t.me/{settings.bot_username}?start=duel_{game.id}"
            text = t(lang,
                     f"Ссылка на партию создана ({tc}).\nОтправьте её другу:\n{link}",
                     f"Game invite created ({tc}).\nSend this link to a friend:\n{link}")
            share_url = f"https://t.me/share/url?url={link}&text={t(lang,'Сыграем в шахматы в DuChess?','Want to play chess on DuChess?')}"
            kb = InlineKeyboardBuilder()
            kb.button(text=t(lang, "Открыть партию", "Open game"), web_app=WebAppInfo(url=f"{settings.webapp_url}/?game={game.id}"))
            kb.button(text=t(lang, "Поделиться", "Share"), url=share_url)
            kb.adjust(1)
            await cb.message.edit_text(text, reply_markup=kb.as_markup())
            await cb.answer()
            return

        if mode == "match":
            # Create/join matchmaking via simple DB logic
            # Find waiting matchmaking game
            res = await session.execute(select(Game).where(
                Game.mode == "pvp_match", Game.status == "waiting", Game.time_control == tc,
                Game.white_id != user.telegram_id
            ).order_by(Game.created_at))
            opp = None
            for g in res.scalars().all():
                if g.white_id != user.telegram_id and g.black_id is None:
                    opp = g
                    break
            if opp:
                opp.black_id = user.telegram_id
                opp.status = "active"
                opp.last_move_at = utcnow()
                await session.commit()
                for pid in [opp.white_id, opp.black_id]:
                    try:
                        await bot.send_message(pid, t(lang, "Соперник найден! Партия началась.", "Opponent found! Game started."),
                                               reply_markup=webapp_kb(lang, f"{settings.webapp_url}/?game={opp.id}", "Открыть партию", "Open game"))
                    except Exception:
                        pass
                await cb.message.edit_text(t(lang, "Соперник найден!", "Opponent found!"),
                                           reply_markup=webapp_kb(lang, f"{settings.webapp_url}/?game={opp.id}", "Открыть партию", "Open game"))
            else:
                game = Game(
                    id=uuid.uuid4(), white_id=user.telegram_id, black_id=None, mode="pvp_match",
                    time_control=tc, initial_seconds=initial, increment_seconds=inc, fen=START_FEN, pgn="",
                    status="waiting", turn="white", white_time_ms=initial_ms, black_time_ms=initial_ms,
                )
                session.add(game)
                await session.commit()
                await cb.message.edit_text(t(lang, "Ищем соперника... Откройте Mini App, статус обновится автоматически.", "Looking for an opponent... Open the Mini App; status will update automatically."),
                                           reply_markup=webapp_kb(lang, f"{settings.webapp_url}/?game={game.id}", "Открыть партию", "Open game"))
            await cb.answer()
            return


@router.callback_query(F.data.startswith("ai:"))
async def on_ai_level(cb: CallbackQuery):
    _, tc, level = cb.data.split(":")
    async with SessionLocal() as session:
        user = await get_or_create_user(session, cb.from_user.id, cb.from_user.username, cb.from_user.first_name, cb.from_user.language_code)
        lang = user.language
        tc_map = {
            "classic": (settings.tc_classic_initial, settings.tc_classic_increment),
            "rapid": (settings.tc_rapid_initial, settings.tc_rapid_increment),
            "blitz": (settings.tc_blitz_initial, settings.tc_blitz_increment),
        }
        initial, inc = tc_map[tc]
        initial_ms = initial * 1000
        # Player plays white by default
        game = Game(
            id=uuid.uuid4(), white_id=user.telegram_id, black_id=None, ai_level=level,
            mode="ai", time_control=tc, initial_seconds=initial, increment_seconds=inc,
            fen=START_FEN, pgn="", status="active", turn="white",
            white_time_ms=initial_ms, black_time_ms=initial_ms, last_move_at=utcnow(),
        )
        session.add(game)
        await session.commit()
        await cb.message.edit_text(
            t(lang, f"Партия против AI ({level}, {tc}) создана.", f"AI game ({level}, {tc}) created."),
            reply_markup=webapp_kb(lang, f"{settings.webapp_url}/?game={game.id}", "Открыть партию", "Open game")
        )
    await cb.answer()


@router.message(Command("games"))
async def cmd_games(message: Message):
    async with SessionLocal() as session:
        user = await get_or_create_user(session, message.from_user.id, message.from_user.username, message.from_user.first_name, message.from_user.language_code)
        lang = user.language
        res = await session.execute(select(Game).where(
            ((Game.white_id == user.telegram_id) | (Game.black_id == user.telegram_id)),
            Game.status.in_(["waiting", "active"])
        ).order_by(Game.created_at.desc()))
        games = res.scalars().all()
        await session.commit()
    if not games:
        await message.answer(t(lang, "У вас нет активных партий. Используйте /new", "No active games. Use /new"))
        return
    kb = InlineKeyboardBuilder()
    for g in games[:10]:
        label = f"{g.time_control} • {g.mode} • {g.status} • {str(g.id)[:8]}"
        kb.button(text=label, web_app=WebAppInfo(url=f"{settings.webapp_url}/?game={g.id}"))
    kb.adjust(1)
    await message.answer(t(lang, "Ваши активные партии:", "Your active games:"), reply_markup=kb.as_markup())


@router.message(Command("stats"))
async def cmd_stats(message: Message):
    async with SessionLocal() as session:
        user = await get_or_create_user(session, message.from_user.id, message.from_user.username, message.from_user.first_name, message.from_user.language_code)
        lang = user.language
        await session.commit()
    text = t(lang,
             f"📊 <b>Ваша статистика</b>\nКлассика: {user.rating_classic} ({user.games_classic} игр)\nРапид: {user.rating_rapid} ({user.games_rapid} игр)\nБлиц: {user.rating_blitz} ({user.games_blitz} игр)",
             f"📊 <b>Your stats</b>\nClassic: {user.rating_classic} ({user.games_classic} games)\nRapid: {user.rating_rapid} ({user.games_rapid} games)\nBlitz: {user.rating_blitz} ({user.games_blitz} games)")
    await message.answer(text, reply_markup=webapp_kb(lang, settings.webapp_url))


@router.message(Command("rating"))
async def cmd_rating(message: Message):
    async with SessionLocal() as session:
        user = await get_or_create_user(session, message.from_user.id, message.from_user.username, message.from_user.first_name, message.from_user.language_code)
        lang = user.language
        # top classic
        res_c = await session.execute(select(User).order_by(User.rating_classic.desc()).limit(10))
        top_c = res_c.scalars().all()
        res_b = await session.execute(select(User).order_by(User.rating_blitz.desc()).limit(10))
        top_b = res_b.scalars().all()
        await session.commit()

    def fmt(users, field):
        lines = []
        for i, u in enumerate(users, 1):
            name = u.username or u.first_name or str(u.telegram_id)
            lines.append(f"{i}. {name} — {getattr(u, field)}")
        return "\n".join(lines) if lines else "-"

    text = t(lang,
             f"🏆 <b>Рейтинг — Классика</b>\n{fmt(top_c,'rating_classic')}\n\n⚡ <b>Рейтинг — Блиц</b>\n{fmt(top_b,'rating_blitz')}",
             f"🏆 <b>Rating — Classic</b>\n{fmt(top_c,'rating_classic')}\n\n⚡ <b>Rating — Blitz</b>\n{fmt(top_b,'rating_blitz')}")
    await message.answer(text, reply_markup=webapp_kb(lang, settings.webapp_url))


@router.message(Command("settings"))
async def cmd_settings(message: Message):
    async with SessionLocal() as session:
        user = await get_or_create_user(session, message.from_user.id, message.from_user.username, message.from_user.first_name, message.from_user.language_code)
        lang = user.language
        await session.commit()
    kb = InlineKeyboardBuilder()
    kb.button(text="Русский", callback_data="lang:ru")
    kb.button(text="English", callback_data="lang:en")
    kb.adjust(2)
    await message.answer(t(lang, "Выберите язык / Choose language:", "Choose language / Выберите язык:"), reply_markup=kb.as_markup())


@router.callback_query(F.data.startswith("lang:"))
async def on_lang(cb: CallbackQuery):
    lang = cb.data.split(":", 1)[1]
    async with SessionLocal() as session:
        user = await get_or_create_user(session, cb.from_user.id, cb.from_user.username, cb.from_user.first_name, cb.from_user.language_code)
        user.language = lang
        await session.commit()
    await cb.message.edit_text("Язык переключён на русский." if lang == "ru" else "Language switched to English.")
    await cb.answer()


@router.message(Command("help"))
async def cmd_help(message: Message):
    async with SessionLocal() as session:
        user = await get_or_create_user(session, message.from_user.id, message.from_user.username, message.from_user.first_name, message.from_user.language_code)
        lang = user.language
        await session.commit()
    text = t(lang,
             "Команды:\n/new — новая партия\n/games — активные партии\n/stats — моя статистика\n/rating — таблица рейтинга\n/settings — язык\n\nОткройте Mini App для игры на доске.",
             "Commands:\n/new — new game\n/games — active games\n/stats — my stats\n/rating — leaderboard\n/settings — language\n\nOpen the Mini App to play on the board.")
    await message.answer(text, reply_markup=webapp_kb(lang, settings.webapp_url))


async def main():
    if not settings.bot_token or settings.bot_token == "PUT_YOUR_BOT_TOKEN_HERE":
        raise RuntimeError("BOT_TOKEN is not set")
    bot = Bot(token=settings.bot_token)
    dp = Dispatcher()
    dp.include_router(router)
    logger.info("DuChess bot starting (long polling)...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
