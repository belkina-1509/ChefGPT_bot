"""
Конфигурация Telegram-бота с Gen API
"""
import os
from dotenv import load_dotenv

# Загружаем переменные окружения из .env файла
load_dotenv()

# Telegram Bot настройки
BOT_TOKEN = os.getenv('BOT_TOKEN')
if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN не найден в переменных окружения. Убедитесь, что файл .env существует и содержит BOT_TOKEN.")

# Gen API настройки
GENAPI_KEY = os.getenv('GENAPI_KEY')
if not GENAPI_KEY:
    raise ValueError("GENAPI_KEY не найден в переменных окружения. Убедитесь, что файл .env существует и содержит GENAPI_KEY.")

# URL эндпоинта Gen API
GENAPI_URL = "https://api.gen-api.ru/api/v1/networks/gpt-4-1"

# Модель
MODEL = "gpt-4.1"  # Согласно документации API

# Параметры модели
TEMPERATURE = 0.3  # Температура для генерации (0.0-1.0)
MAX_TOKENS = 1000  # Максимальное количество токенов в ответе

# Цены за 1000 токенов (в рублях)
PRICE_INPUT_PER_1000 = 0.4   # Входные токены
PRICE_OUTPUT_PER_1000 = 1.6  # Выходные токены

# Настройки логирования
LOG_LEVEL = os.getenv('LOG_LEVEL', 'INFO')
