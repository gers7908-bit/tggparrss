"""Базовые юнит-тесты для проверки логики базы данных, анализатора и парсера."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from analyzer import PriceAnalyzer
from database import PriceDatabase
from notifier import NotificationSender
from parser import GiftOffer, MarketParser


class TestGiftBot(unittest.TestCase):
    """Тесты основных модулей без подключения к Telegram API."""

    def test_analyzer_discount_and_profitability(self) -> None:
        analyzer = PriceAnalyzer(min_discount=50, max_discount=75)
        self.assertEqual(analyzer.calculate_discount(50, 100), 50.0)
        self.assertEqual(analyzer.calculate_discount(25, 100), 75.0)
        self.assertTrue(analyzer.is_profitable(50.0))
        self.assertTrue(analyzer.is_profitable(62.5))
        self.assertTrue(analyzer.is_profitable(75.0))
        # Защита от неликвида (< 50%) и скама (> 75%)
        self.assertFalse(analyzer.is_profitable(49.9))
        self.assertFalse(analyzer.is_profitable(75.1))

    def test_database_average_cleanup_and_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = str(Path(tmp_dir) / "test.db")
            db = PriceDatabase(db_path)
            try:
                now = datetime.now(timezone.utc)
                db.save_new_price("Plush Pepe", 100, now - timedelta(hours=2))
                db.save_new_price("Plush Pepe", 200, now - timedelta(hours=1))
                db.save_new_price("Plush Pepe", 500, now - timedelta(days=10))

                avg = db.get_market_average("Plush Pepe", hours=24)
                self.assertAlmostEqual(avg, 150.0)

                deleted = db.cleanup_old_data(days=7)
                self.assertEqual(deleted, 1)

                link = "https://t.me/market/123"
                self.assertFalse(db.is_notification_sent(link))
                db.save_notification_sent("Plush Pepe", 60, 150, 60.0, link)
                self.assertTrue(db.is_notification_sent(link))
            finally:
                db.close()

    def test_parser_and_formatter(self) -> None:
        text = (
            "Подарок: Plush Pepe #42\n"
            "Цена: 75 Stars\n"
            "Ссылка: https://t.me/giftmarket/42"
        )
        ts = datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc)
        offer = MarketParser.parse_message_text(text, default_link="https://t.me/fallback/1", timestamp=ts)
        self.assertIsNotNone(offer)
        assert isinstance(offer, GiftOffer)
        self.assertEqual(offer.gift_name, "Plush Pepe #42")
        self.assertEqual(offer.price, 75.0)
        self.assertEqual(offer.offer_link, "https://t.me/giftmarket/42")

        msg = NotificationSender.format_message(offer, market_price=150.0, discount_percent=50.0)
        self.assertIn("🎁 ВЫГОДНОЕ ПРЕДЛОЖЕНИЕ!", msg)
        self.assertIn("Подарок: Plush Pepe #42", msg)
        self.assertIn("Скидка: 50% ниже рынка", msg)


if __name__ == "__main__":
    unittest.main()
