"""Модуль работы с базой данных SQLite для хранения цен и истории уведомлений."""

import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Optional

logger = logging.getLogger(__name__)


class PriceDatabase:
    """Класс для управления базой данных рыночных цен и отправленных уведомлений."""

    def __init__(self, db_path: str = "market_prices.db") -> None:
        """Инициализирует подключение к SQLite и создаёт необходимые таблицы."""
        self.db_path = db_path
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._create_tables()

    def _create_tables(self) -> None:
        """Создаёт таблицы market_prices и notifications_sent, если они не существуют."""
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS market_prices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    gift_name TEXT NOT NULL,
                    price REAL NOT NULL,
                    timestamp DATETIME NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_market_prices_name_time
                ON market_prices (gift_name, timestamp)
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notifications_sent (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    gift_name TEXT NOT NULL,
                    price REAL NOT NULL,
                    market_price REAL NOT NULL,
                    discount_percent REAL NOT NULL,
                    offer_link TEXT NOT NULL,
                    sent_at DATETIME NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_notifications_link
                ON notifications_sent (offer_link)
                """
            )
        logger.debug("Таблицы базы данных успешно инициализированы (%s).", self.db_path)

    @staticmethod
    def _now_utc_iso() -> str:
        """Возвращает текущее время UTC в формате ISO 8601."""
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    def save_new_price(
        self, gift_name: str, price: float, timestamp: Optional[datetime] = None
    ) -> None:
        """Сохраняет новую цену подарка в таблицу market_prices."""
        ts_str = (
            timestamp.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            if timestamp is not None
            else self._now_utc_iso()
        )
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO market_prices (gift_name, price, timestamp)
                VALUES (?, ?, ?)
                """,
                (gift_name.strip(), float(price), ts_str),
            )
        logger.debug("Сохранена цена: %s — %.2f Stars (%s).", gift_name, price, ts_str)

    def get_market_average(self, gift_name: str, hours: int = 24) -> Optional[float]:
        """Возвращает среднюю рыночную цену подарка за последние N часов."""
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        cursor = self._conn.execute(
            """
            SELECT AVG(price) AS avg_price, COUNT(*) AS cnt
            FROM market_prices
            WHERE LOWER(gift_name) = LOWER(?) AND timestamp >= ?
            """,
            (gift_name.strip(), cutoff),
        )
        row = cursor.fetchone()
        if row is None or row["cnt"] == 0 or row["avg_price"] is None:
            return None
        return float(row["avg_price"])

    def is_notification_sent(self, offer_link: str) -> bool:
        """Проверяет, отправлялось ли уже уведомление по данной ссылке на предложение."""
        cursor = self._conn.execute(
            """
            SELECT 1 FROM notifications_sent
            WHERE offer_link = ?
            LIMIT 1
            """,
            (offer_link,),
        )
        return cursor.fetchone() is not None

    def save_notification_sent(
        self,
        gift_name: str,
        price: float,
        market_price: float,
        discount_percent: float,
        offer_link: str,
    ) -> None:
        """Сохраняет запись об отправленном уведомлении для защиты от спама."""
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO notifications_sent
                    (gift_name, price, market_price, discount_percent, offer_link, sent_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    gift_name.strip(),
                    float(price),
                    float(market_price),
                    float(discount_percent),
                    offer_link,
                    self._now_utc_iso(),
                ),
            )
        logger.debug("Записано отправленное уведомление для %s (%s).", gift_name, offer_link)

    def cleanup_old_data(self, days: int = 7) -> int:
        """Удаляет записи старше указанного количества дней. Возвращает число удалённых строк."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        with self._conn:
            cur_prices = self._conn.execute(
                "DELETE FROM market_prices WHERE timestamp < ?", (cutoff,)
            )
            cur_notif = self._conn.execute(
                "DELETE FROM notifications_sent WHERE sent_at < ?", (cutoff,)
            )
        deleted = (cur_prices.rowcount or 0) + (cur_notif.rowcount or 0)
        if deleted > 0:
            logger.info("Очистка БД: удалено %d устаревших записей (старше %d дн.).", deleted, days)
        return deleted

    def close(self) -> None:
        """Закрывает соединение с базой данных."""
        self._conn.close()
        logger.debug("Соединение с базой данных закрыто.")
