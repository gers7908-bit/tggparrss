"""Модуль парсинга сообщений маркетплейса подарков через Telegram userbot (Telethon)."""

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Awaitable, Callable, Iterable, Optional

from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.tl.functions.payments import GetResaleStarGiftsRequest, GetStarGiftsRequest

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
        if self._handler_registered or not self.monitored_channels:
            return

        @self.client.on(events.NewMessage(chats=self.monitored_channels))
        async def _handle_new_message(event: events.NewMessage.Event) -> None:
            await self._process_event(event)

        self._handler_registered = True
        logger.info("Обработчик событий зарегистрирован для каналов: %s", self.monitored_channels)

    async def poll_official_market(self) -> int:
        """
        Опрашивает официальный маркетплейс подарков Telegram (Stars) через MTProto API.
        Возвращает количество обработанных предложений.
        """
        processed = 0
        try:
            gifts_resp = await self.client(GetStarGiftsRequest(hash=0))
        except FloodWaitError as exc:
            logger.warning("FloodWait при получении списка подарков: ожидание %d сек.", exc.seconds)
            await asyncio.sleep(exc.seconds + 1)
            return 0
        except Exception:
            logger.exception("Ошибка при запросе списка подарков GetStarGiftsRequest.")
            return 0

        gifts = getattr(gifts_resp, "gifts", []) or []
        resale_gifts = [g for g in gifts if getattr(g, "resale_min_stars", None)]
        logger.info("Опрос официального маркета: найдено %d коллекций на перепродаже.", len(resale_gifts))

        for gift in resale_gifts:
            gift_id = getattr(gift, "id", None)
            if gift_id is None:
                continue

            await self._apply_rate_limit()
            try:
                resale_resp = await self.client(
                    GetResaleStarGiftsRequest(
                        gift_id=gift_id,
                        offset="",
                        limit=20,
                        sort_by_price=True,
                        stars_only=True,
                    )
                )
            except FloodWaitError as exc:
                logger.warning("FloodWait при опросе перепродажи (gift_id=%s): %d сек.", gift_id, exc.seconds)
                await asyncio.sleep(exc.seconds + 1)
                continue
            except Exception:
                logger.exception("Ошибка при запросе GetResaleStarGiftsRequest для gift_id=%s.", gift_id)
                continue

            for item in getattr(resale_resp, "gifts", []) or []:
                price = self._extract_resell_stars(item)
                if price is None or price <= 0:
                    continue

                title = getattr(item, "title", None) or f"Gift #{gift_id}"
                slug = getattr(item, "slug", None)
                num = getattr(item, "num", None)
                offer_link = (
                    f"https://t.me/nft/{slug}"
                    if slug
                    else f"tg://resolve?domain=gifts&gift_id={gift_id}&num={num or ''}"
                )

                offer = GiftOffer(
                    gift_name=title,
                    price=float(price),
                    offer_link=offer_link,
                    timestamp=datetime.now(timezone.utc),
                )
                await self.on_offer(offer)
                processed += 1

        return processed

    @staticmethod
    def _extract_resell_stars(item: object) -> Optional[float]:
        """Извлекает цену в Stars из объекта StarGiftUnique (resell_amount)."""
        amounts = getattr(item, "resell_amount", None) or []
        for amt in amounts:
            # StarsAmount имеет поле amount и не имеет currency (в отличие от StarsTonAmount)
            if type(amt).__name__ == "StarsAmount" and getattr(amt, "amount", 0) > 0:
                return float(amt.amount)
        return None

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
