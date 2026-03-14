"""
Telegram бот с Claude AI
Зависимости: pip install python-telegram-bot anthropic

Переменные окружения:
  TELEGRAM_TOKEN  — токен от @BotFather
  ANTHROPIC_KEY   — ключ от platform.anthropic.com
"""

import os
import asyncio
from anthropic import AsyncAnthropic
from telegram import Update
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler,
    ContextTypes, filters
)

# ── Клиенты ──────────────────────────────────────────────────────────────────
anthropic = AsyncAnthropic(api_key=os.environ["ANTHROPIC_KEY"])

# ── Хранение истории (in-memory, один dict на user_id) ────────────────────────
# Формат: { user_id: [ {"role": "user"|"assistant", "content": "..."}, ... ] }
chat_histories: dict[int, list[dict]] = {}

SYSTEM_PROMPT = (
    "Ты дружелюбный и умный ассистент. "
    "Отвечай на языке пользователя. "
    "Будь лаконичен, но полезен."
)
MAX_HISTORY = 20  # максимум сообщений в памяти (10 туров)


# ── Вспомогательные функции ───────────────────────────────────────────────────

def get_history(user_id: int) -> list[dict]:
    return chat_histories.setdefault(user_id, [])

def add_message(user_id: int, role: str, content: str) -> None:
    history = get_history(user_id)
    history.append({"role": role, "content": content})
    # Обрезаем до MAX_HISTORY, всегда парами (user+assistant)
    if len(history) > MAX_HISTORY:
        chat_histories[user_id] = history[-MAX_HISTORY:]


# ── Команды ───────────────────────────────────────────────────────────────────

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat_histories.pop(user.id, None)  # сбрасываем историю при /start
    await update.message.reply_text(
        f"Привет, {user.first_name}! 👋\n"
        "Я ИИ-ассистент на базе Claude. Просто напиши мне что-нибудь.\n\n"
        "Команды:\n"
        "/start — начать заново\n"
        "/reset — сбросить историю чата\n"
        "/help  — справка"
    )

async def cmd_reset(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    chat_histories.pop(update.effective_user.id, None)
    await update.message.reply_text("🔄 История очищена. Начинаем с чистого листа!")

async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "ℹ️ *Как пользоваться*\n\n"
        "Просто пиши — бот помнит весь контекст нашего разговора.\n"
        "Ответы стримятся (появляются по мере генерации).\n\n"
        "/reset — сбросить память чата",
        parse_mode="Markdown"
    )


# ── Основной обработчик сообщений со стримингом ───────────────────────────────

async def handle_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    user_text = update.message.text

    # Добавляем сообщение пользователя в историю
    add_message(user_id, "user", user_text)

    # Отправляем заглушку, которую будем редактировать
    placeholder = await update.message.reply_text("⏳")

    full_response = ""
    last_sent = ""

    try:
        # Стриминг через Claude API
        async with anthropic.messages.stream(
            model="claude-sonnet-4-20250514",
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            messages=get_history(user_id),
        ) as stream:
            async for text_chunk in stream.text_stream:
                full_response += text_chunk

                # Обновляем сообщение каждые ~100 символов, чтобы не спамить API
                if len(full_response) - len(last_sent) >= 100:
                    try:
                        await placeholder.edit_text(full_response + " ▌")
                        last_sent = full_response
                    except Exception:
                        pass  # игнорируем ошибки редактирования (flood limits)

        # Финальное обновление без курсора
        await placeholder.edit_text(full_response)

    except Exception as e:
        await placeholder.edit_text(f"❌ Ошибка: {e}")
        # Убираем сообщение пользователя из истории при ошибке
        history = get_history(user_id)
        if history and history[-1]["role"] == "user":
            history.pop()
        return

    # Сохраняем ответ ассистента в историю
    add_message(user_id, "assistant", full_response)


# ── Запуск ────────────────────────────────────────────────────────────────────

def main() -> None:
    token = os.environ["TELEGRAM_TOKEN"]

    app = (
        ApplicationBuilder()
        .token(token)
        .build()
    )

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("reset", cmd_reset))
    app.add_handler(CommandHandler("help",  cmd_help))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    print("✅ Бот запущен. Ctrl+C для остановки.")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
