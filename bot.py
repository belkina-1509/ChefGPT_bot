"""
Главный файл Telegram-бота с Gen API
"""
import asyncio
import logging
import sys
import warnings
import json
import re

# Подавляем предупреждения от pydantic о конфликте имен полей
warnings.filterwarnings('ignore', message='.*Field.*has conflict with protected namespace.*')

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command
from aiogram.types import Message

from config import BOT_TOKEN, LOG_LEVEL
from api_client import generate_response
from context_manager import ContextManager

# Настройка логирования
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('bot.log', encoding='utf-8')
    ]
)

logger = logging.getLogger(__name__)

# Инициализация бота и диспетчера
bot = Bot(
    token=BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)

dp = Dispatcher()

# Менеджер контекста
context_manager = ContextManager(max_messages=20)


def _format_recipe_response(response_text: str) -> str:
    """
    Форматирует JSON ответ с рецептом в читаемый вид.
    
    Args:
        response_text: Текст ответа от API (может быть JSON)
    
    Returns:
        str: Отформатированный текст рецепта
    """
    try:
        # Пытаемся найти JSON в тексте (может быть обернут в markdown или текст)
        json_match = re.search(r'\{.*\}', response_text, re.DOTALL)
        if json_match:
            json_str = json_match.group(0)
            recipe_data = json.loads(json_str)
            
            # Форматируем рецепт
            formatted = []
            
            if "title" in recipe_data:
                formatted.append(f"🍳 <b>{recipe_data['title']}</b>\n")
            
            if "ingredients" in recipe_data and isinstance(recipe_data["ingredients"], list):
                formatted.append("📋 <b>Ингредиенты:</b>")
                for ingredient in recipe_data["ingredients"]:
                    formatted.append(f"• {ingredient}")
                formatted.append("")
            
            if "steps" in recipe_data and isinstance(recipe_data["steps"], list):
                formatted.append("👨‍🍳 <b>Приготовление:</b>")
                for step in recipe_data["steps"]:
                    # Убираем дублирующиеся номера, если шаг начинается с "число. число."
                    # Модель уже включает номера в шаги согласно примеру в системном промпте
                    step_str = str(step)
                    # Удаляем паттерн дублирующихся номеров (например, "1. 1. " -> "1. ")
                    # Ищем паттерн: число точка пробел число точка пробел
                    step_clean = re.sub(r'^(\d+)\.\s+\1\.\s+', r'\1. ', step_str)
                    formatted.append(step_clean)
                formatted.append("")
            
            if "notes" in recipe_data and isinstance(recipe_data["notes"], list):
                formatted.append("💡 <b>Советы и замечания:</b>")
                for note in recipe_data["notes"]:
                    formatted.append(f"• {note}")
            
            return "\n".join(formatted)
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        logger.debug(f"Не удалось распарсить JSON ответ: {e}")
        # Если не удалось распарсить, возвращаем оригинальный текст
        return response_text
    
    # Если JSON не найден, возвращаем оригинальный текст
    return response_text


@dp.message(Command("start"))
async def cmd_start(message: Message):
    """Обработчик команды /start"""
    await message.answer(
        "👨‍🍳 Привет! Я твой кулинарный ассистент — эксперт по домашней кулинарии с 15-летним опытом!\n\n"
        "🍳 Что я умею:\n"
        "• Создавать подробные рецепты блюд\n"
        "• Давать практические советы по готовке\n"
        "• Предупреждать о частых ошибках\n"
        "• Предлагать замены ингредиентов\n\n"
        "📝 Просто напиши мне название блюда или опиши, что хочешь приготовить, и я дам тебе полный рецепт!\n\n"
        "Команды:\n"
        "/reset - очистить контекст диалога\n"
        "/start - показать это сообщение"
    )
    logger.info(f"Пользователь {message.from_user.id} ({message.from_user.username}) запустил бота")


@dp.message(Command("reset"))
async def cmd_reset(message: Message):
    """Обработчик команды /reset - очистка контекста"""
    user_id = message.from_user.id
    context_manager.clear_context(user_id)
    await message.answer("✅ Контекст диалога очищен. Готов помочь с новым рецептом! 👨‍🍳")
    logger.info(f"Пользователь {user_id} очистил контекст")


@dp.message(F.text)
async def handle_message(message: Message):
    """Обработчик обычных текстовых сообщений"""
    user_id = message.from_user.id
    user_text = message.text
    
    logger.info(f"Получено сообщение от пользователя {user_id}: {user_text[:100]}...")
    
    # Отправляем сообщение о том, что бот думает
    thinking_msg = await message.answer("🤔 Думаю...")
    
    try:
        # Получаем контекст пользователя
        context = context_manager.get_context(user_id)
        
        # Добавляем новое сообщение пользователя в контекст
        context_manager.add_message(user_id, "user", user_text)
        
        # Обновляем контекст (включая новое сообщение)
        context = context_manager.get_context(user_id)
        
        # Генерируем ответ через Gen API
        result = await generate_response(messages=context)
        
        if result.get("error"):
            # Если произошла ошибка
            error_response = f"❌ Произошла ошибка: {result['response']}"
            await thinking_msg.edit_text(error_response)
            logger.error(f"Ошибка при генерации ответа для пользователя {user_id}: {result['error']}")
        else:
            # Получаем ответ
            bot_response = result.get("response", "Извините, не удалось получить ответ.")
            
            # Пытаемся распарсить JSON и красиво отформатировать
            formatted_response = _format_recipe_response(bot_response)
            
            # Добавляем ответ бота в контекст (оригинальный JSON)
            context_manager.add_message(user_id, "assistant", bot_response)
            
            # Отправляем отформатированный ответ пользователю
            await thinking_msg.edit_text(formatted_response)
            
            # Логируем успешный ответ
            logger.info(
                f"Ответ отправлен пользователю {user_id}. "
                f"Токены: {result.get('input_tokens', 0)}/{result.get('output_tokens', 0)}, "
                f"Стоимость: {result.get('cost', 0):.4f} ₽"
            )
    
    except Exception as e:
        error_msg = f"❌ Произошла ошибка при обработке сообщения: {str(e)}"
        await thinking_msg.edit_text(error_msg)
        logger.error(f"Ошибка при обработке сообщения от пользователя {user_id}: {e}", exc_info=True)


@dp.message()
async def handle_other(message: Message):
    """Обработчик для всех остальных типов сообщений"""
    await message.answer("Извините, я понимаю только текстовые сообщения. Пожалуйста, отправьте текст.")


async def main():
    """Главная функция для запуска бота"""
    logger.info("🚀 Запуск Telegram-бота с Gen API...")
    
    try:
        # Проверяем, что бот инициализирован
        bot_info = await bot.get_me()
        logger.info(f"✅ Бот запущен: @{bot_info.username} ({bot_info.first_name})")
        
        # Запускаем polling
        await dp.start_polling(bot)
    
    except Exception as e:
        logger.error(f"❌ Критическая ошибка при запуске бота: {e}", exc_info=True)
        raise
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("⚠️  Бот остановлен пользователем")
    except Exception as e:
        logger.error(f"❌ Критическая ошибка: {e}", exc_info=True)
