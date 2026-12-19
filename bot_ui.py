"""Отдельный Telegram-бот для управления настройками и получения уведомлений."""

import logging
from typing import Callable, Optional

from telethon import Button, TelegramClient, events

import config
from analyzer import PriceAnalyzer

logger = logging.getLogger(__name__)


class ControlBot:
    """Интерактивный бот с кнопками для настройки параметров парсинга и скидок."""

    def __init__(
        self,
        bot_token: str,
        api_id: int,
        api_hash: str,
        analyzer: PriceAnalyzer,
        owner_id: str | int = config.USER_ID,
        on_interval_change: Optional[Callable[[int], None]] = None,
    ) -> None:
        """Инициализирует клиент отдельного бота и состояние настроек."""
        self.bot_token = bot_token
        self.client = TelegramClient("control_bot_session", api_id, api_hash)
        self.analyzer = analyzer
        self.owner_id = self._normalize_owner(owner_id)
        self.on_interval_change = on_interval_change
        self.poll_interval = int(config.MARKET_POLL_INTERVAL)
        self.is_paused = False
        self.owner_chat_id: Optional[int] = (
            self.owner_id if isinstance(self.owner_id, int) else None
        )

    @staticmethod
    def _normalize_owner(owner_id: str | int) -> str | int:
        if isinstance(owner_id, int):
            return owner_id
        stripped = str(owner_id).strip().lstrip("@")
        if stripped.lstrip("-").isdigit():
            return int(stripped)
        return stripped.lower()

    def _is_owner(self, sender_id: int, username: Optional[str]) -> bool:
        """Проверяет, что команду отправил владелец бота."""
        if isinstance(self.owner_id, int):
            return sender_id == self.owner_id
        if username and username.lower() == str(self.owner_id):
            return True
        return False

    def _build_menu_text(self) -> str:
        status = "⏸ На паузе" if self.is_paused else "▶️ Активен"
        return (
            "⚙️ **Панель управления парсером подарков**\n\n"
            f"• Статус: **{status}**\n"
            f"• Мин. скидка: **{self.analyzer.min_discount:g}%**\n"
            f"• Макс. скидка: **{self.analyzer.max_discount:g}%**\n"
            f"• Интервал опроса: **{self.poll_interval} сек.**\n\n"
            "Выберите действие ниже:"
        )

    def _build_menu_buttons(self) -> list[list[Button]]:
        toggle_text = "▶️ Возобновить" if self.is_paused else "⏸ Пауза"
        return [
            [Button.inline(toggle_text, b"toggle_pause")],
            [
                Button.inline("Мин -5%", b"min_dec"),
                Button.inline("Мин +5%", b"min_inc"),
            ],
            [
                Button.inline("Макс -5%", b"max_dec"),
                Button.inline("Макс +5%", b"max_inc"),
            ],
            [
                Button.inline("⏱ 30с", b"int_30"),
                Button.inline("⏱ 60с", b"int_60"),
                Button.inline("⏱ 120с", b"int_120"),
                Button.inline("⏱ 300с", b"int_300"),
            ],
            [Button.inline("🔄 Обновить статус", b"refresh")],
        ]

    def register_handlers(self) -> None:
        """Регистрирует команды /start, /menu и обработчики inline-кнопок."""

        @self.client.on(events.NewMessage(pattern=r"^/(start|menu)$"))
        async def _handle_start(event: events.NewMessage.Event) -> None:
            sender = await event.get_sender()
            username = getattr(sender, "username", None)
            if not self._is_owner(event.sender_id, username):
                await event.respond("⛔ Доступ запрещён.")
                return

            self.owner_chat_id = event.chat_id
            await event.respond(
                self._build_menu_text(),
                buttons=self._build_menu_buttons(),
                parse_mode="md",
            )

        @self.client.on(events.CallbackQuery)
        async def _handle_callback(event: events.CallbackQuery.Event) -> None:
            sender = await event.get_sender()
            username = getattr(sender, "username", None)
            if not self._is_owner(event.sender_id, username):
                await event.answer("⛔ Доступ запрещён.", alert=True)
                return

            self.owner_chat_id = event.chat_id
            data = event.data.decode("utf-8")

            if data == "toggle_pause":
                self.is_paused = not self.is_paused
            elif data == "min_dec":
                self.analyzer.min_discount = max(5.0, self.analyzer.min_discount - 5.0)
            elif data == "min_inc":
                self.analyzer.min_discount = min(
                    self.analyzer.max_discount - 5.0, self.analyzer.min_discount + 5.0
                )
            elif data == "max_dec":
                self.analyzer.max_discount = max(
                    self.analyzer.min_discount + 5.0, self.analyzer.max_discount - 5.0
                )
            elif data == "max_inc":
                self.analyzer.max_discount = min(95.0, self.analyzer.max_discount + 5.0)
            elif data.startswith("int_"):
                new_interval = int(data.split("_")[1])
                self.poll_interval = new_interval
                if self.on_interval_change:
                    self.on_interval_change(new_interval)

            await event.edit(
                self._build_menu_text(),
                buttons=self._build_menu_buttons(),
                parse_mode="md",
            )
            await event.answer("Настройки обновлены")

    async def start(self) -> None:
        """Запускает отдельного бота по BOT_TOKEN."""
        self.register_handlers()
        await self.client.start(bot_token=self.bot_token)
        logger.info("Управляющий бот успешно запущен.")

    async def disconnect(self) -> None:
        """Останавливает управляющего бота."""
        if self.client.is_connected():
            await self.client.disconnect()
