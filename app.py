import asyncio
import sqlite3
import httpx
import logging
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, Router
from aiogram.types import Message, CallbackQuery
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.types import BufferedInputFile

# --- НАСТРОЙКА ЛОГИРОВАНИЯ ---
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("bot.log", encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# --- ТОКЕН ТЕЛЕГРАМ-БОТА ---
  TELEGRAM_BOT_TOKEN = "YOU TOKEN"

# --- ИНИЦИАЛИЗАЦИЯ БАЗЫ ДАННЫХ ---
def initialize_database():
    conn = sqlite3.connect("bot.db")
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            chat_id INTEGER PRIMARY KEY,
            username TEXT,
            password TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.commit()
    conn.close()
    logger.info("✅ База данных bot.db инициализирована.")


# --- ВСПОМОГАТЕЛЬНАЯ ФУНКЦИЯ: Человеческое название дня ---
def get_human_readable_date(date_str: str) -> str:
    try:
        date = datetime.strptime(date_str, "%Y-%m-%d").date()
        today = datetime.now().date()
        if date == today:
            return "сегодня"
        elif date == today - timedelta(days=1):
            return "вчера"
        elif date == today + timedelta(days=1):
            return "завтра"
        else:
            return date_str
    except Exception as e:
        logger.error(f"Ошибка при преобразовании даты '{date_str}': {e}")
        return date_str


# --- РАБОТА С БАЗОЙ ДАННЫХ ---
async def get_user_credentials(chat_id: int) -> dict | None:
    conn = sqlite3.connect("bot.db")
    cursor = conn.cursor()
    cursor.execute("SELECT username, password FROM users WHERE chat_id = ?", (chat_id,))
    row = cursor.fetchone()
    conn.close()
    if row:
        return {
            "username": row[0],
            "password": row[1]
        }
    return None


async def save_user_credentials(chat_id: int, username: str, password: str):
    conn = sqlite3.connect("bot.db")
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR REPLACE INTO users (chat_id, username, password)
        VALUES (?, ?, ?)
    """, (chat_id, username, password))
    conn.commit()
    conn.close()
    logger.info(f"✅ Учетные данные для chat_id={chat_id} сохранены.")


# --- АВТОРИЗАЦИЯ НА СЕРВЕРЕ ---
async def login_to_api(username: str, password: str) -> str | None:
    url = "https://msapi.top-academy.ru/api/v2/auth/login"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:142.0) Gecko/20100101 Firefox/142.0",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "ru_RU, ru",
        "Authorization": "Bearer null",
        "Content-Type": "application/json",
        "Sec-GPC": "1",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-site",
        "Referer": "https://journal.top-academy.ru/",
    }
    payload = {
        "application_key": "6a56a5df2667e65aab73ce76d1dd737f7d1faef9c52e8b8c55ac75f565d8e8a6",
        "id_city": None,
        "password": password,
        "username": username
    }

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(url, json=payload, headers=headers)
            if response.status_code == 200:
                data = response.json()
                token = data.get("access_token")
                logger.info(f"✅ Успешная авторизация для пользователя '{username}'.")
                return token
            else:
                logger.error(f"[LOGIN ERROR] {response.status_code}: {response.text} для пользователя '{username}'")
                return None
    except Exception as e:
        logger.error(f"[LOGIN EXCEPTION] {e} для пользователя '{username}'")
        return None


# --- КЛАВИАТУРЫ ---
def main_menu_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="📅 Расписание", callback_data="schedule")
    builder.button(text="📋 Вся посещаемость", callback_data="attendance")
    builder.button(text="👤 Профиль", callback_data="profile")
    builder.button(text="🚪 Выйти", callback_data="logout")  # <-- ДОБАВЛЕНО
    builder.adjust(1)
    return builder.as_markup()


def date_selection_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="⏪ Вчера", callback_data="date_yesterday")
    builder.button(text="📌 Сегодня", callback_data="date_today")
    builder.button(text="⏩ Завтра", callback_data="date_tomorrow")
    builder.button(text="⬅️ Назад", callback_data="menu")
    builder.adjust(2, 2)
    return builder.as_markup()


# --- ГЛОБАЛЬНОЕ СОСТОЯНИЕ ---
user_state = {}


# --- ОБРАБОТЧИКИ КОМАНД ---
async def cmd_start(message: Message):
    chat_id = message.chat.id
    user_data = await get_user_credentials(chat_id)
    logger.info(f"Пользователь {chat_id} вызвал команду /start")

    if user_data and user_data["username"] and user_data["password"]:
        await message.answer(f"✅ Ты уже в системе как {user_data['username']}.")
        await show_main_menu(message)
    else:
        await message.answer("🔐 Введите ваш логин от journal.top-academy.ru:")
        user_state[chat_id] = {"step": "awaiting_username"}


async def handle_text(message: Message):
    chat_id = message.chat.id
    text = message.text.strip()
    logger.info(f"Пользователь {chat_id} отправил текст: '{text}'")

    if chat_id not in user_state:
        await unknown_message(message)
        return

    state = user_state[chat_id]

    if state.get("step") == "awaiting_username":
        user_state[chat_id] = {
            "step": "awaiting_password",
            "username": text
        }
        await message.answer("🔑 Теперь введите ваш пароль:")
        return

    elif state.get("step") == "awaiting_password":
        username = state["username"]
        password = text

        token = await login_to_api(username, password)
        if token:
            await save_user_credentials(chat_id, username, password)
            del user_state[chat_id]
            await message.answer("✅ Успешный вход!")
            await show_main_menu(message)
        else:
            del user_state[chat_id]
            await message.answer("❌ Неверный логин или пароль. Попробуй /start снова.")

        return

    await unknown_message(message)


async def cmd_schedule(message: Message):
    chat_id = message.chat.id
    logger.info(f"Пользователь {chat_id} вызвал команду /schedule")
    user_data = await get_user_credentials(chat_id)
    if not user_data or not user_data["username"] or not user_data["password"]:
        await message.answer("Сначала войди в аккаунт через /start")
        return
    await show_date_selection_menu(message)


async def unknown_message(message: Message):
    chat_id = message.chat.id
    logger.warning(f"Пользователь {chat_id} отправил неизвестную команду: '{message.text}'")
    await message.answer("Я не знаю такой команды. Попробуй /start или /schedule")


# --- ОБРАБОТЧИКИ КНОПОК ---
async def handle_callback(callback: CallbackQuery):
    await callback.answer()
    chat_id = callback.message.chat.id
    callback_data = callback.data
    logger.info(f"Пользователь {chat_id} нажал кнопку с callback_data '{callback_data}'")

    if callback.data == "schedule":
        await show_date_selection_menu(callback.message)
    elif callback.data == "menu":
        await show_main_menu(callback.message)
    elif callback.data in ["date_today", "date_yesterday", "date_tomorrow"]:
        offset = {"date_today": 0, "date_yesterday": -1, "date_tomorrow": 1}[callback.data]
        target_date = (datetime.now() + timedelta(days=offset)).strftime("%Y-%m-%d")
        await show_schedule(chat_id, target_date, callback.bot)
    elif callback.data == "attendance":
        await show_attendance(chat_id, callback.bot)
    elif callback.data == "profile":
        await show_profile(chat_id, callback.bot)
    elif callback.data == "logout":  # <-- ДОБАВЛЕНО
        await handle_logout(chat_id, callback.bot)
        return  # Не показываем меню после выхода


# --- МЕНЮ: ГЛАВНОЕ ---
async def show_main_menu(message: Message):
    chat_id = message.chat.id
    logger.info(f"Пользователь {chat_id} перешел в главное меню")
    await message.answer("👋 Привет! Выбери действие:", reply_markup=main_menu_keyboard())


# --- МЕНЮ: ВЫБОР ДНЯ ---
async def show_date_selection_menu(message: Message):
    chat_id = message.chat.id
    logger.info(f"Пользователь {chat_id} открыл меню выбора даты")
    await message.answer("📅 Выбери день:", reply_markup=date_selection_keyboard())


# --- ПОКАЗ РАСПИСАНИЯ ---
async def show_schedule(chat_id: int, date: str, bot: Bot):
    loading_message = await bot.send_message(chat_id=chat_id, text="⏳ Загружаю расписание...")

    try:
        user_data = await get_user_credentials(chat_id)
        if not user_data or not user_data["username"] or not user_data["password"]:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=loading_message.message_id,
                text="⚠️ Сначала войди в аккаунт через /start"
            )
            logger.warning(f"Пользователь {chat_id} попытался получить расписание без авторизации")
            return

        token = await login_to_api(user_data["username"], user_data["password"])
        if not token:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=loading_message.message_id,
                text="❌ Не удалось войти в аккаунт. Проверь логин/пароль."
            )
            logger.error(f"Не удалось получить токен для пользователя {chat_id} при запросе расписания")
            return

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:142.0) Gecko/20100101 Firefox/142.0",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "ru_RU, ru",
            "Authorization": f"Bearer {token}",
            "Sec-GPC": "1",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-site",
            "Referer": "https://journal.top-academy.ru/",
        }

        url = f"https://msapi.top-academy.ru/api/v2/schedule/operations/get-by-date?date_filter={date}"

        async with httpx.AsyncClient() as client:
            response = await client.get(url, headers=headers)

        if response.status_code != 200:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=loading_message.message_id,
                text="❌ Не удалось загрузить расписание. Сервер вернул ошибку."
            )
            logger.error(f"[HTTP ERROR] {response.status_code} - {response.text} для пользователя {chat_id}, дата {date}")
            return

        data = response.json()
        if not isinstance(data, list):
            data = []

        if not data:
            display_date = get_human_readable_date(date)
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=loading_message.message_id,
                text=f"📅 На {display_date} занятий нет."
            )
            logger.info(f"Для пользователя {chat_id} на дату {date} занятий не найдено")
            return

        display_date_label = get_human_readable_date(date)
        message_text = f"📅 *Расписание на {display_date_label}:*\n\n"

        for item in data:
            lesson_number = item.get("lesson", "?")
            time_start = item.get("started_at", "--:--")
            time_end = item.get("finished_at", "--:--")
            subject = item.get("subject_name", "Неизвестно")
            teacher = item.get("teacher_name", "")
            room = item.get("room_name", "")

            message_text += f"{lesson_number}️⃣ *{subject}*\n"
            message_text += f"   🕒 {time_start} – {time_end}\n"
            if teacher:
                message_text += f"   👨‍🏫 {teacher}\n"
            if room:
                message_text += f"   📍 {room}\n"
            message_text += "\n"

        if len(message_text) > 4000:
            message_text = message_text[:3990] + "\n\n... (обрезано)"

        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=loading_message.message_id,
            text=message_text,
            parse_mode="Markdown"
        )
        logger.info(f"Расписание на {date} успешно отправлено пользователю {chat_id}")

    except Exception as ex:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=loading_message.message_id,
            text="⚠️ Произошла ошибка при загрузке расписания."
        )
        logger.error(f"[SCHEDULE ERROR] {ex} для пользователя {chat_id}, дата {date}")


# --- ПОКАЗ ВСЕЙ ПООСЕЩАЕМОСТИ С ОЦЕНКАМИ И ПРЕПОДАВАТЕЛЯМИ ---
async def show_attendance(chat_id: int, bot: Bot):
    loading_message = await bot.send_message(chat_id=chat_id, text="⏳ Загружаю посещаемость...")

    try:
        user_data = await get_user_credentials(chat_id)
        if not user_data or not user_data["username"] or not user_data["password"]:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=loading_message.message_id,
                text="⚠️ Сначала войди в аккаунт через /start"
            )
            return

        token = await login_to_api(user_data["username"], user_data["password"])
        if not token:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=loading_message.message_id,
                text="❌ Не удалось войти в аккаунт. Проверь логин/пароль."
            )
            return

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:142.0) Gecko/20100101 Firefox/142.0",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "ru_RU, ru",
            "Authorization": f"Bearer {token}",
            "Sec-GPC": "1",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-site",
            "Referer": "https://journal.top-academy.ru/",
        }

        url = "https://msapi.top-academy.ru/api/v2/progress/operations/student-visits"

        async with httpx.AsyncClient() as client:
            response = await client.get(url, headers=headers)

        logger.debug(f"[ATTENDANCE] Status Code: {response.status_code}")
        logger.debug(f"[ATTENDANCE] Response Preview: {response.text[:500]}")

        if response.status_code != 200:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=loading_message.message_id,
                text=f"❌ Ошибка сервера: {response.status_code}"
            )
            logger.error(f"[ATTENDANCE HTTP ERROR] {response.status_code} - {response.text[:500]}")
            return

        try:
            data = response.json()
        except Exception as json_ex:
            logger.error(f"[ATTENDANCE JSON ERROR] {json_ex}")
            logger.error(f"[RESPONSE WAS] {response.text[:1000]}")
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=loading_message.message_id,
                text="❌ Сервер вернул неожиданный формат данных."
            )
            return

        if not isinstance(data, list):
            data = []

        if not data:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=loading_message.message_id,
                text="📋 Данные о посещаемости отсутствуют."
            )
            return

        data.sort(key=lambda x: x.get("date_visit", ""), reverse=True)
        message_text = "📋 Вся посещаемость:\n\n"

        for visit in data:
            date_str = visit.get("date_visit", "—")
            subject = visit.get("spec_name", "Неизвестно")
            teacher = visit.get("teacher_name", "—")
            status = "✅ Был" if visit.get("status_was") == 1 else "❌ Не был"
            grade = visit.get("class_work_mark", "—")

            message_text += f"{status} {date_str}\n📚 {subject}\n👨‍🏫 {teacher}\n⭐ Оценка: {grade}\n\n"

        if len(message_text) > 4000:
            message_text = message_text[:3990] + "\n\n... (обрезано)"

        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=loading_message.message_id,
            text=message_text,
        )

    except Exception as ex:
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=loading_message.message_id,
                text="⚠️ Произошла ошибка при загрузке посещаемости."
            )
        except Exception:
            await bot.send_message(
                chat_id=chat_id,
                text="⚠️ Произошла ошибка при загрузке посещаемости."
            )
        logger.error(f"[ATTENDANCE EXCEPTION] {ex} для пользователя {chat_id}")


# --- ПОКАЗ ПРОФИЛЯ ---
async def show_profile(chat_id: int, bot: Bot):
    loading_message = await bot.send_message(chat_id=chat_id, text="⏳ Загружаю профиль...")

    try:
        user_data = await get_user_credentials(chat_id)
        if not user_data or not user_data["username"] or not user_data["password"]:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=loading_message.message_id,
                text="⚠️ Сначала войди в аккаунт через /start"
            )
            return

        token = await login_to_api(user_data["username"], user_data["password"])
        if not token:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=loading_message.message_id,
                text="❌ Не удалось войти в аккаунт. Проверь логин/пароль."
            )
            return

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:142.0) Gecko/20100101 Firefox/142.0",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "ru_RU, ru",
            "Authorization": f"Bearer {token}",
            "Sec-GPC": "1",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-site",
            "Referer": "https://journal.top-academy.ru/",
        }

        url = "https://msapi.top-academy.ru/api/v2/profile/operations/settings"

        async with httpx.AsyncClient() as client:
            response = await client.get(url, headers=headers)

        if response.status_code != 200:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=loading_message.message_id,
                text=f"❌ Ошибка сервера при загрузке профиля: {response.status_code}"
            )
            logger.error(f"[PROFILE ERROR] {response.status_code} - {response.text}")
            return

        profile_data = response.json()

        message_text = "👤 *Ваш профиль:*\n\n"

        full_name = profile_data.get("ful_name", "Не указано")
        email = profile_data.get("email", "Не указано")
        date_birth = profile_data.get("date_birth", "Не указано")
        address = profile_data.get("address", "Не указано")
        study = profile_data.get("study", "Не указано")

        message_text += f"*ФИО:* {full_name}\n"
        message_text += f"*Email:* {email}\n"
        message_text += f"*Дата рождения:* {date_birth}\n"
        message_text += f"*Адрес:* {address}\n"
        message_text += f"*Учебное заведение:* {study}\n"

        phones = profile_data.get("phones", [])
        if phones:
            phone_list = "\n".join([f"📱 {p.get('phone_number', 'Не указан')}" for p in phones])
            message_text += f"\n*Телефоны:*\n{phone_list}\n"

        links = profile_data.get("links", [])
        if links:
            social_list = []
            for link in links:
                name = link.get("name", "Соцсеть")
                value = link.get("value")
                if value:
                    social_list.append(f"🔗 {name}: {value}")

            if social_list:
                message_text += f"\n*Социальные сети:*\n" + "\n".join(social_list)

        fill_percentage = profile_data.get("fill_percentage", 0)
        message_text += f"\n\n*Заполненность профиля:* {fill_percentage}%"

        if len(message_text) > 4000:
            message_text = message_text[:3990] + "\n\n... (обрезано)"

        photo_url = profile_data.get("photo_path")
        caption = message_text

        if photo_url and photo_url.strip():
            try:
                photo_url = photo_url.strip()
                async with httpx.AsyncClient(follow_redirects=True) as client:
                    photo_response = await client.get(photo_url, headers=headers)
                    if photo_response.status_code == 200:
                        photo_bytes = photo_response.content

                        input_file = BufferedInputFile(
                            photo_bytes,
                            filename="profile_photo.jpg"
                        )

                        await bot.send_photo(
                            chat_id=chat_id,
                            photo=input_file,
                            caption=caption,
                            parse_mode="Markdown"
                        )

                        await bot.delete_message(
                            chat_id=chat_id,
                            message_id=loading_message.message_id
                        )

                        logger.info(f"Фото профиля успешно отправлено пользователю {chat_id}")
                        return
                    else:
                        logger.warning(f"Не удалось загрузить фото по URL: {photo_url} (статус {photo_response.status_code})")
            except Exception as photo_ex:
                logger.error(f"Ошибка при загрузке фото: {photo_ex}")

        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=loading_message.message_id,
            text=message_text,
            parse_mode="Markdown"
        )

    except Exception as ex:
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=loading_message.message_id,
                text="⚠️ Произошла ошибка при загрузке профиля."
            )
        except Exception:
            await bot.send_message(
                chat_id=chat_id,
                text="⚠️ Произошла ошибка при загрузке профиля."
            )
        logger.error(f"[PROFILE EXCEPTION] {ex} для пользователя {chat_id}")


# --- ОБРАБОТЧИК: ВЫХОД ИЗ АККАУНТА ---
async def handle_logout(chat_id: int, bot: Bot):
    try:
        conn = sqlite3.connect("bot.db")
        cursor = conn.cursor()
        cursor.execute("DELETE FROM users WHERE chat_id = ?", (chat_id,))
        conn.commit()
        conn.close()

        if chat_id in user_state:
            del user_state[chat_id]

        logger.info(f"✅ Пользователь {chat_id} успешно вышел из аккаунта.")
        await bot.send_message(chat_id, "🚪 Ты успешно вышел из аккаунта.\n\nЧтобы войти снова — отправь /start")
    except Exception as e:
        logger.error(f"[LOGOUT ERROR] {e} для пользователя {chat_id}")
        await bot.send_message(chat_id, "⚠️ Произошла ошибка при выходе. Попробуй /start.")


# --- ОСНОВНАЯ ФУНКЦИЯ ЗАПУСКА ---
async def main():
    initialize_database()

    bot = Bot(token=TELEGRAM_BOT_TOKEN)
    dp = Dispatcher()

    router = Router()

    # Регистрация обработчиков
    router.message.register(cmd_start, Command("start"))
    router.message.register(cmd_schedule, Command("schedule"))
    router.message.register(handle_text)
    router.callback_query.register(handle_callback)

    dp.include_router(router)

    bot_info = await bot.get_me()
    logger.info(f"🚀 Бот @{bot_info.username} запущен! Файл БД: bot.db")
    logger.info("Нажмите Ctrl+C для остановки.")

    await dp.start_polling(bot)


# --- ТОЧКА ВХОДА ---
if __name__ == "__main__":
    asyncio.run(main())
