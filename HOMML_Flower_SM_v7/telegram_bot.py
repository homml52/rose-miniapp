"""Telegram bot for the interactive ASCII rose.

Interactive mode: set BOT_TOKEN and WEB_APP_URL (HTTPS, e.g. GitHub Pages).
Fallback: without WEB_APP_URL, /flower sends the procedural flower.gif.
"""
from __future__ import annotations

import os
from pathlib import Path

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
    WebAppInfo,
)
from telegram.ext import Application, CommandHandler, ContextTypes

BASE_DIR = Path(__file__).resolve().parent
FLOWER_GIF = BASE_DIR / "flower.gif"


def interactive_markup(url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("Открыть интерактивный цветок", web_app=WebAppInfo(url=url))]]
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if message is None:
        return
    web_url = os.environ.get("WEB_APP_URL", "").strip()
    if web_url:
        await message.reply_text(
            "Для тебя 🌸\nНажми на кнопку, чтобы открыть цветок. Коснись его — он рассыплется, коснись ещё раз — соберётся снова.",
            reply_markup=interactive_markup(web_url),
        )
    else:
        await message.reply_text(
            "Привет! Отправь /flower, чтобы получить анимацию. Для интерактивного режима добавь WEB_APP_URL."
        )


async def flower(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if message is None:
        return
    web_url = os.environ.get("WEB_APP_URL", "").strip()
    if web_url:
        await message.reply_text(
            "Коснись цветка, чтобы рассыпать его на символы. Повтори касание, чтобы он расцвёл снова.",
            reply_markup=interactive_markup(web_url),
        )
        return
    if not FLOWER_GIF.exists():
        await message.reply_text(
            "Сначала создай GIF: py bloom.py --export-gif flower.gif"
        )
        return
    with FLOWER_GIF.open("rb") as animation:
        await message.reply_animation(animation=animation, caption="Для тебя")


async def gif(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if message is None:
        return
    if not FLOWER_GIF.exists():
        await message.reply_text("Сначала создай GIF: py bloom.py --export-gif flower.gif")
        return
    with FLOWER_GIF.open("rb") as animation:
        await message.reply_animation(animation=animation, caption="Для тебя")


def main() -> None:
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("Не задан BOT_TOKEN. Добавь токен бота в переменные среды.")
    web_url = os.environ.get("WEB_APP_URL", "").strip()
    if web_url and not web_url.startswith("https://"):
        raise SystemExit("WEB_APP_URL должен начинаться с https://")

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("flower", flower))
    app.add_handler(CommandHandler("gif", gif))
    app.run_polling()


if __name__ == "__main__":
    main()
