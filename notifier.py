"""Модуль отправки уведомлений пользователю в личные сообщения."""

import asyncio
import logging
from typing import Set

from telethon import TelegramClient
from telethon.errors import FloodWaitError

import config
from database import PriceDatabase
from parser import GiftOffer

logger = logging.getLogger(__name__)


class NotificationSender:
    """Отправляет уведомления о выгодных предложениях с защитой от спама."""

    def __init__(
        self,
        client: TelegramClient,
        database: PriceDatabase,
        user_id: str | int = config.USER_ID,
        rate_limit_seconds: float = config.RATE_LIMIT_SECONDS,
    ) -> None:
        """Инициализирует отправитель уведомлений."""
        self.client = client
        self.database = database
        self.user_id = self._normalize_user_id(user_id)
        self.rate_limit_seconds = rate_limit_seconds
        self._sent_cache: Set[str] = set()

    @staticmethod
    def _normalize_user_id(user_id: str | int) -> str | int:
        """Преобразует числовой строковый USER_ID в int, сохраняя @username как str."""
        if isinstance(user_id, int):
            return user_id
        stripped = str(user_id).strip()
        if stripped.lstrip("-").isdigit():
            return int(stripped)
        return stripped

    @staticmethod
    def format_message(
        offer: GiftOffer, market_price: float, discount_percent: float
    ) -> str:
        """Форматирует сообщение строго по шаблону из технического задания."""
        ts_formatted = offer.timestamp.strftime("%Y-%m-%d %H:%M:%S")
        return (
            "🎁 ВЫГОДНОЕ ПРЕДЛОЖЕНИЕ!\n\n"
            f"Подарок: {offer.gift_name}\n"
            f"Цена: {offer.price:g} Stars\n"
            f"Рыночная цена: {market_price:g} Stars\n"
            f"Скидка: {discount_percent:g}% ниже рынка\n\n"
            f"🔗 Ссылка: {offer.offer_link}\n"
            f"⏰ Размещено: {ts_formatted}\n\n"
            "💡 Рекомендация: Отличный шанс для перепродажи!"
        )

    async def send_notification(
        self, offer: GiftOffer, market_price: float, discount_percent: float
    ) -> bool:
        """Отправляет уведомление пользователю, если оно ещё не отправлялось ранее."""
        if offer.offer_link in self._sent_cache or self.database.is_notification_sent(
            offer.offer_link
        ):
            logger.debug("Уведомление для %s уже отправлялось, пропуск.", offer.offer_link)
            return False

        message = self.format_message(offer, market_price, discount_percent)

        try:
            await self.client.send_message(self.user_id, message)
            self._sent_cache.add(offer.offer_link)
            self.database.save_notification_sent(
                gift_name=offer.gift_name,
                price=offer.price,
                market_price=market_price,
                discount_percent=discount_percent,
                offer_link=offer.offer_link,
            )
            logger.info(
                "Отправлено уведомление: %s за %g Stars (скидка %g%%).",
                offer.gift_name,
                offer.price,
                discount_percent,
            )
            await asyncio.sleep(self.rate_limit_seconds)
            return True
        except FloodWaitError as exc:
            logger.warning("FloodWait при отправке уведомления: ожидание %d сек.", exc.seconds)
            await asyncio.sleep(exc.seconds + 1)
            return False
        except Exception:
            logger.exception("Не удалось отправить уведомление пользователю %s.", self.user_id)
            return False
