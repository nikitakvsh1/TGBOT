import asyncio
import sqlite3
import re
from datetime import datetime
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

API_TOKEN = "8205210431:AAFgF5wjZHg0dAPLFFLTSf0mD3ncqHg9QXQ"

ALLOWED_USERS = [5014115467, 987654321]  # <--- Замени на свои ID
DB_NAME = "sentences.db"

# --- Инициализация бота/хранилища ---
storage = MemoryStorage()
bot = Bot(token=API_TOKEN)
dp = Dispatcher(storage=storage)


# === БД ===
def init_db():
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    # таблица доступных
    cur.execute("""
        CREATE TABLE IF NOT EXISTS sentences (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL
        )
    """)
    # таблица использованных (если старой нет — создастся с нужными колонками)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS used_sentences (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL,
            user TEXT,
            used_at TEXT
        )
    """)
    # минимальная миграция: если колонка user отсутствует, добавим
    cur.execute("PRAGMA table_info(used_sentences)")
    cols = [c[1] for c in cur.fetchall()]
    if "user" not in cols:
        try:
            cur.execute("ALTER TABLE used_sentences ADD COLUMN user TEXT")
        except Exception:
            pass
    conn.commit()
    conn.close()


def add_sentence(text: str):
    with sqlite3.connect(DB_NAME) as conn:
        cur = conn.cursor()
        cur.execute("INSERT INTO sentences (text) VALUES (?)", (text,))
        conn.commit()


def get_next_sentence_row():
    with sqlite3.connect(DB_NAME) as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, text FROM sentences ORDER BY id ASC LIMIT 1")
        return cur.fetchone()


def mark_sentence_used(sentence_id: int, username: str):
    with sqlite3.connect(DB_NAME) as conn:
        cur = conn.cursor()
        cur.execute("SELECT text FROM sentences WHERE id=?", (sentence_id,))
        row = cur.fetchone()
        if not row:
            return None
        text = row[0]
        cur.execute(
            "INSERT INTO used_sentences (text, user, used_at) VALUES (?, ?, ?)",
            (text, username, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        )
        cur.execute("DELETE FROM sentences WHERE id=?", (sentence_id,))
        conn.commit()
        return text


def get_all_sentences():
    with sqlite3.connect(DB_NAME) as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, text FROM sentences ORDER BY id ASC")
        return cur.fetchall()


def get_used_sentences():
    with sqlite3.connect(DB_NAME) as conn:
        cur = conn.cursor()
        cur.execute("SELECT text, user, used_at FROM used_sentences ORDER BY used_at DESC")
        return cur.fetchall()


def delete_sentence_by_id(sentence_id: int):
    with sqlite3.connect(DB_NAME) as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM sentences WHERE id=?", (sentence_id,))
        conn.commit()


def return_last_used_to_front():
    """Берём последнее used, удаляем его из used_sentences и вставляем в начало sentences (минимальный id)."""
    with sqlite3.connect(DB_NAME) as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, text FROM used_sentences ORDER BY used_at DESC LIMIT 1")
        row = cur.fetchone()
        if not row:
            return None
        used_id, text = row
        # удаляем запись из used
        cur.execute("DELETE FROM used_sentences WHERE id=?", (used_id,))
        # выясняем минимальный id в sentences
        cur.execute("SELECT MIN(id) FROM sentences")
        r = cur.fetchone()
        min_id = r[0] if r else None
        new_id = (min_id - 1) if min_id is not None else 1
        # вставляем с новым id (чтобы был первым)
        cur.execute("INSERT INTO sentences (id, text) VALUES (?, ?)", (new_id, text))
        conn.commit()
        return text


def sentence_exists_in_sentences(text: str) -> bool:
    with sqlite3.connect(DB_NAME) as conn:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM sentences WHERE text=?", (text,))
        return cur.fetchone() is not None


# === Валидация шаблона ===
def validate_template(text: str) -> bool:
    pattern = r"^[А-ЯЁ][а-яё]+ [А-ЯЁ][а-яё]+ [А-ЯЁ][а-яё]+ \d{2}\.\d{2}\.\d{4} \d{4} \d{6} \d{2}\.\d{2}\.\d{4} \d{12}$"
    return bool(re.match(pattern, text))


def pretty_username(user: types.User) -> str:
    return f"@{user.username}" if user.username else user.full_name


# === FSM для удаления ===
class DeleteSentence(StatesGroup):
    choosing = State()


# === Клавиатуры ===
def main_keyboard(user_id: int) -> ReplyKeyboardMarkup:
    buttons = [
        [KeyboardButton(text="🎲 Дай предложение")],
        [KeyboardButton(text="📋 Посмотреть все предложения")]
    ]
    if user_id in ALLOWED_USERS:
        buttons.insert(1, [
            KeyboardButton(text="➕ Добавить предложение"),
            KeyboardButton(text="🗑 Удалить предложение"),
            KeyboardButton(text="🗂 Использованные предложения")
        ])
    return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True)


def cancel_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="❌ Отмена")]], resize_keyboard=True)


# Команды/тексты, которые должны прерывать режим удаления (чтобы при нажатии на кнопку выйти из состояния)
COMMAND_TEXTS = {
    "🎲 Дай предложение",
    "📋 Посмотреть все предложения",
    "➕ Добавить предложение",
    "🗑 Удалить предложение",
    "🗂 Использованные предложения",
    "❌ Отмена",
    "/start",
    "🏠 Главное меню"
}


# === Обработчики ===
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer("Привет! Выбери действие:", reply_markup=main_keyboard(message.from_user.id))


@dp.message(lambda m: m.text == "🎲 Дай предложение")
async def cmd_get_sentence(message: types.Message, state: FSMContext):
    await state.clear()
    row = get_next_sentence_row()
    if not row:
        await message.answer("📭 Предложения закончились!")
        return
    sentence_id, text = row
    username = pretty_username(message.from_user)
    mark_sentence_used(sentence_id, username)

    # inline-кнопка возврата
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="♻ Вернуть предложение", callback_data=f"return:{sentence_id}")]
    ])

    sent_msg = await message.answer(
        f"✨ Твоё предложение:\n\n{text}\n\n🟢 Взято: {username}",
        reply_markup=kb
    )

    # уведомление админам
    for admin_id in ALLOWED_USERS:
        if admin_id != message.from_user.id:
            try:
                await bot.send_message(admin_id, f"📢 Пользователь {username} взял предложение:\n\n{text}")
            except Exception:
                pass


@dp.callback_query(lambda c: c.data and c.data.startswith("return:"))
async def process_return_sentence(callback: types.CallbackQuery):
    try:
        sentence_id = int(callback.data.split(":")[1])
    except Exception:
        await callback.answer("Ошибка возврата.")
        return

    with sqlite3.connect(DB_NAME) as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, text FROM used_sentences ORDER BY id DESC LIMIT 1")
        row = cur.fetchone()

    if not row:
        await callback.answer("⚠ Это предложение уже вернуть нельзя.")
        return

    used_id, text = row

    with sqlite3.connect(DB_NAME) as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM used_sentences WHERE id=?", (used_id,))
        cur.execute("SELECT MIN(id) FROM sentences")
        r = cur.fetchone()
        min_id = r[0] if r else None
        new_id = (min_id - 1) if min_id is not None else 1
        cur.execute("INSERT INTO sentences (id, text) VALUES (?, ?)", (new_id, text))
        conn.commit()

    try:
        await callback.message.delete()
    except Exception:
        pass

    await callback.answer("♻ Предложение возвращено!")

    for admin in ALLOWED_USERS:
        if admin != callback.from_user.id:
            try:
                await bot.send_message(admin, f"♻ Пользователь {pretty_username(callback.from_user)} вернул предложение:\n\n{text}")
            except Exception:
                pass



@dp.message(lambda m: m.text == "📋 Посмотреть все предложения")
async def cmd_show_all(message: types.Message, state: FSMContext):
    await state.clear()
    sentences = get_all_sentences()
    if not sentences:
        await message.answer("📭 В базе пока нет предложений.")
        return
    parts = []
    for i, (sid, s) in enumerate(sentences, start=1):
        parts.append(f"📌 {i}. {s}")
        parts.append("────────")
    text = "\n".join(parts).rstrip("────────")
    for chunk in [text[i:i + 4000] for i in range(0, len(text), 4000)]:
        await message.answer(chunk)


@dp.message(lambda m: m.text == "🗂 Использованные предложения")
async def cmd_used_sentences(message: types.Message, state: FSMContext):
    await state.clear()
    if message.from_user.id not in ALLOWED_USERS:
        await message.answer("⛔ У тебя нет прав смотреть использованные предложения.")
        return
    used = get_used_sentences()
    if not used:
        await message.answer("📭 Использованных предложений пока нет.")
        return
    parts = []
    for i, (text, user, used_at) in enumerate(used, start=1):
        parts.append(f"📌 {i}. {text}")
        parts.append(f"   👤 {user or '-'} | 🕒 {used_at}")
        parts.append("────────")
    out = "\n".join(parts).rstrip("────────")
    for chunk in [out[i:i + 4000] for i in range(0, len(out), 4000)]:
        await message.answer(chunk)


@dp.message(lambda m: m.text == "➕ Добавить предложение")
async def cmd_add_mode(message: types.Message, state: FSMContext):
    await state.clear()
    if message.from_user.id not in ALLOWED_USERS:
        await message.answer("⛔ У тебя нет прав добавлять предложения.")
        return
    await message.answer(
        "✍ Отправь предложение в формате:\n"
        "Фамилия Имя Отчество 21.08.1995 9219 465792 21.08.2025 123456789012"
    )


@dp.message(lambda m: validate_template(m.text))
async def process_add_sentence(message: types.Message):
    if message.from_user.id not in ALLOWED_USERS:
        return
    if sentence_exists_in_sentences(message.text):
        await message.answer("⚠ Такое предложение уже существует в текущей базе!")
        return
    add_sentence(message.text)
    await message.answer("✅ Предложение добавлено!")
    # можно уведомить других админов
    for admin in ALLOWED_USERS:
        if admin != message.from_user.id:
            try:
                await bot.send_message(admin, f"➕ Добавлено новое предложение:\n{message.text}")
            except Exception:
                pass


# --- Удаление предложений: включаем режим ожидания номера ---
@dp.message(lambda m: m.text == "🗑 Удалить предложение")
async def cmd_delete_sentence(message: types.Message, state: FSMContext):
    if message.from_user.id not in ALLOWED_USERS:
        await message.answer("⛔ У тебя нет прав удалять предложения.")
        return
    sentences = get_all_sentences()
    if not sentences:
        await message.answer("📭 В базе нет предложений для удаления.")
        return
    # красивый список
    lines = []
    for i, s in enumerate(sentences, start=1):
        lines.append(f"📌 {i}. {s[1]}")
        lines.append("────────")
    text = "\n".join(lines).rstrip("────────")
    await state.set_state(DeleteSentence.choosing)
    await state.update_data(sentences=sentences)
    await message.answer("Выбери **номер** предложения для удаления (или нажми ❌ Отмена):\n\n" + text,
                         reply_markup=cancel_keyboard(), parse_mode="Markdown")


@dp.message(DeleteSentence.choosing)
async def process_delete_choice(message: types.Message, state: FSMContext):
    txt = (message.text or "").strip()
    # если нажали одну из основных кнопок — выйти из состояния и выполнить её
    if txt in COMMAND_TEXTS:
        await state.clear()
        # вызвать соответствующий обработчик вручную
        if txt == "🎲 Дай предложение":
            await cmd_get_sentence(message, state)
        elif txt == "📋 Посмотреть все предложения":
            await cmd_show_all(message, state)
        elif txt == "➕ Добавить предложение":
            await cmd_add_mode(message, state)
        elif txt == "🗂 Использованные предложения":
            await cmd_used_sentences(message, state)
        else:  # Отмена или /start или прочее
            await cmd_start(message, state)
        return

    # иначе ожидаем число
    if not txt.isdigit():
        await message.answer("❌ Введи корректный номер или нажми ❌ Отмена.")
        return
    index = int(txt) - 1
    data = await state.get_data()
    sentences = data.get("sentences", [])
    if index < 0 or index >= len(sentences):
        await message.answer("❌ Неверный номер. Попробуй снова или нажми ❌ Отмена.")
        return
    sentence_id = sentences[index][0]
    delete_sentence_by_id(sentence_id)
    await message.answer("✅ Предложение удалено. Теперь его можно добавить заново.", reply_markup=main_keyboard(message.from_user.id))
    await state.clear()


# --- Возврат последнего использованного (если нужно) ---
@dp.message(lambda m: m.text == "♻ Вернуть последнее")
async def cmd_return_last(message: types.Message, state: FSMContext):
    await state.clear()
    if message.from_user.id not in ALLOWED_USERS:
        await message.answer("⛔ У тебя нет прав.")
        return
    returned = return_last_used_to_front()
    if returned:
        await message.answer(f"♻ Предложение возвращено и теперь будет первым:\n\n{returned}")
        # уведомить админов (кроме того, кто вернул)
        for admin in ALLOWED_USERS:
            if admin != message.from_user.id:
                try:
                    await bot.send_message(admin, f"♻ {pretty_username(message.from_user)} вернул предложение:\n\n{returned}")
                except Exception:
                    pass
    else:
        await message.answer("📭 Нет использованных предложений для возврата.")


# --- Обработчик добавления/всё остальное: catch-all для админов ---
@dp.message()
async def catch_all(message: types.Message, state: FSMContext):
    # если админ вводит произвольный текст — попробуем добавить, иначе игнорируем
    if message.from_user.id in ALLOWED_USERS:
        text = (message.text or "").strip()
        if not text:
            return
        if validate_template(text):
            if sentence_exists_in_sentences(text):
                await message.answer("⚠ Такое предложение уже существует в текущей базе!")
            else:
                add_sentence(text)
                await message.answer("✅ Предложение добавлено!")
            return
        # возможно это команда/нажатие — игнорируем здесь, т.к. другие хэндлеры сработают
    else:
        # не-админы не могут добавлять — игнор
        return


# --- Запуск ---
async def main():
    init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
