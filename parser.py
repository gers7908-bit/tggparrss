"""Модуль парсинга сообщений маркетплейса подарков через Telegram userbot (Telethon)."""

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Awaitable, Callable, Iterable, Optional

from telethon import TelegramClient, events
from telethon.errors import FloodWaitError

import config

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GiftOffer:
    """Структура распарсенного предложения о продаже подарка."""

    gift_name: str
    price: float
    offer_link: str
    timestamp: datetime


class MarketParser:
    """Userbot-парсер каналов/чатов маркетплейса подарков Telegram."""

    # Регулярные выражения для извлечения цены в Stars и названия подарка
    _PRICE_PATTERNS = (
        re.compile(r"(?:цена|price|стоимость)\s*[:\-–]?\s*(\d+(?:[.,]\d+)?)\s*(?:stars|⭐|★|звезд\w*)", re.IGNORECASE),
        re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:stars|⭐|★|звезд\w*)", re.IGNORECASE),
    )
    _NAME_PATTERN = re.compile(
        r"(?:подарок|gift|название|item)\s*[:\-–]?\s*([^\n\r|]+)", re.IGNORECASE
    )
    _LINK_PATTERN = re.compile(r"(https?://t\.me/[^\s]+)", re.IGNORECASE)

    def __init__(
        self,
        client: TelegramClient,
        monitored_channels: Iterable[str | int],
        on_offer: Callable[[GiftOffer], Awaitable[None]],
        rate_limit_seconds: float = config.RATE_LIMIT_SECONDS,
    ) -> None:
        """Инициализирует парсер, список каналов и коллбэк обработки новых предложений."""
        self.client = client
        self.monitored_channels = list(monitored_channels)
        self.on_offer = on_offer
        self.rate_limit_seconds = rate_limit_seconds
        self._last_processed_at = 0.0
        self._handler_registered = False

    def register_handlers(self) -> None:
        """Регистрирует обработчик новых сообщений в отслеживаемых каналах."""
        if self._handler_registered:
            return

        @self.client.on(events.NewMessage(chats=self.monitored_channels))
        async def _handle_new_message(event: events.NewMessage.Event) -> None:
            await self._process_event(event)

        self._handler_registered = True
        logger.info("Обработчик событий зарегистрирован для каналов: %s", self.monitored_channels)

    async def _apply_rate_limit(self) -> None:
        """Ограничивает частоту обработки для защиты от блокировок Telegram API."""
        loop = asyncio.get_running_loop()
        now = loop.time()
        elapsed = now - self._last_processed_at
        if elapsed < self.rate_limit_seconds:
            await asyncio.sleep(self.rate_limit_seconds - elapsed)
        self._last_processed_at = loop.time()

    async def _process_event(self, event: events.NewMessage.Event) -> None:
        """Извлекает данные из события и передаёт их в обработчик контроллера."""
        try:
            await self._apply_rate_limit()
            text = event.raw_text or ""
            if not text.strip():
                return

            chat = await event.get_chat()
            username = getattr(chat, "username", None)
            default_link = (
                f"https://t.me/{username}/{event.id}"
                if username
                else f"tg://openmessage?chat_id={event.chat_id}&message_id={event.id}"
            )
            msg_time = event.date or datetime.now(timezone.utc)

            offer = self.parse_message_text(text, default_link=default_link, timestamp=msg_time)
            if offer is None:
                logger.debug("Сообщение %s не распознано как предложение подарка.", default_link)
                return

            await self.on_offer(offer)
        except FloodWaitError as exc:
            logger.warning("Получен FloodWait от Telegram API: ожидание %d сек.", exc.seconds)
            await asyncio.sleep(exc.seconds + 1)
        except Exception:
            logger.exception("Ошибка при обработке нового сообщения из канала.")

    @classmethod
    def parse_message_text(
        cls,
        text: str,
        default_link: str,
        timestamp: Optional[datetime] = None,
    ) -> Optional[GiftOffer]:
        """Парсит текст сообщения и возвращает GiftOffer или None, если формат не подошёл."""
        price: Optional[float] = None
        for pattern in cls._PRICE_PATTERNS:
            match = pattern.search(text)
            if match:
                price_str = match.group(1).replace(",", ".")
                try:
                    price = float(price_str)
                    if price > 0:
                        break
                except ValueError:
                    price = None

        if price is None or price <= 0:
            return None

        name_match = cls._NAME_PATTERN.search(text)
        if name_match:
            gift_name = name_match.group(1).strip(" \t\r\n-—:🎁")
        else:
            # Берём первую осмысленную строку без цены и ссылки
            first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
            gift_name = re.sub(r"https?://\S+", "", first_line).strip(" \t-—:🎁")

        if not gift_name:
            return None

        link_match = cls._LINK_PATTERN.search(text)
        offer_link = link_match.group(1) if link_match else default_link

        return GiftOffer(
            gift_name=gift_name,
            price=price,
            offer_link=offer_link,
            timestamp=timestamp or datetime.now(timezone.utc),
        )
