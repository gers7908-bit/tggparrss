"""Конфигурация Telegram-бота для парсинга маркета подарков."""

import os

# Данные для подключения userbot к Telegram API (получить на https://my.telegram.org)
API_ID = os.getenv("TG_API_ID", "твой_api_id")
API_HASH = os.getenv("TG_API_HASH", "твой_api_hash")
PHONE_NUMBER = os.getenv("TG_PHONE_NUMBER", "твой_номер_телефона")

# ID пользователя (или @username), которому будут отправляться уведомления в личку
USER_ID = os.getenv("TG_USER_ID", "твой_user_id_для_уведомлений")

# Список каналов и чатов маркетплейса подарков для мониторинга
MONITORED_CHANNELS = [
    "@channel1",
    "@channel2",
]

# Диапазон выгодной скидки в процентах (50% - 75% ниже рынка)
MIN_DISCOUNT = 50  # минимальный процент скидки (защита от неликвида)
MAX_DISCOUNT = 75  # максимальный процент скидки (защита от скама)

# Интервал периодических задач (очистка старых данных, проверка состояния) в секундах
UPDATE_INTERVAL = 300

# Настройки базы данных, логирования и защиты от rate limit
DB_PATH = os.getenv("BOT_DB_PATH", "market_prices.db")
LOG_FILE = os.getenv("BOT_LOG_FILE", "bot.log")
SESSION_NAME = os.getenv("TG_SESSION_NAME", "gift_parser_session")
DATA_RETENTION_DAYS = 7
MARKET_AVERAGE_HOURS = 24
RATE_LIMIT_SECONDS = 1.5
RECONNECT_DELAY_SECONDS = 10
