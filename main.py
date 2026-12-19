"""Главный контроллер и точка входа Telegram-бота для парсинга маркета подарков."""

import asyncio
import logging
import signal
from typing import Optional

from telethon import TelegramClient

import config
from analyzer import PriceAnalyzer
from bot_ui import ControlBot
from database import PriceDatabase
from notifier import NotificationSender
from parser import GiftOffer, MarketParser


def setup_logging() -> None:
    """Настраивает подробное логирование в файл bot.log и в консоль."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        handlers=[
            logging.FileHandler(config.LOG_FILE, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


logger = logging.getLogger(__name__)


class BotController:
    """Координирует работу парсера, базы данных, анализатора цен и уведомлений."""

    def __init__(self) -> None:
        """Инициализирует все модули системы."""
        self.database = PriceDatabase(config.DB_PATH)
        self.analyzer = PriceAnalyzer(
            min_discount=config.MIN_DISCOUNT,
            max_discount=config.MAX_DISCOUNT,
        )
        self.client = TelegramClient(
            config.SESSION_NAME,
            int(config.API_ID),
            config.API_HASH,
        )
        self.control_bot: Optional[ControlBot] = None
        notify_client = self.client
        if config.BOT_TOKEN and config.BOT_TOKEN != "твой_bot_token":
            self.control_bot = ControlBot(
                bot_token=config.BOT_TOKEN,
                api_id=int(config.API_ID),
                api_hash=config.API_HASH,
                analyzer=self.analyzer,
                owner_id=config.USER_ID,
            )
            notify_client = self.control_bot.client

        self.notifier = NotificationSender(
            client=notify_client,
            database=self.database,
            user_id=config.USER_ID,
            rate_limit_seconds=config.RATE_LIMIT_SECONDS,
        )
        self.parser = MarketParser(
            client=self.client,
            monitored_channels=config.MONITORED_CHANNELS,
            on_offer=self.handle_offer,
            rate_limit_seconds=config.RATE_LIMIT_SECONDS,
        )
        self._stop_event = asyncio.Event()
        self._maintenance_task: Optional[asyncio.Task[None]] = None
        self._market_poll_task: Optional[asyncio.Task[None]] = None

    async def handle_offer(self, offer: GiftOffer) -> None:
        """Обрабатывает новое предложение: сохраняет цену, считает скидку и шлёт уведомление."""
        market_avg = self.database.get_market_average(
            offer.gift_name, hours=config.MARKET_AVERAGE_HOURS
        )
        self.database.save_new_price(offer.gift_name, offer.price, offer.timestamp)

        if market_avg is None:
            logger.info(
                "Первая запись цены для '%s': %g Stars (недостаточно данных для анализа).",
                offer.gift_name,
                offer.price,
            )
            return

        discount = self.analyzer.calculate_discount(offer.price, market_avg)
        logger.info(
            "Анализ '%s': цена=%g, рынок=%.2f, скидка=%.2f%%.",
            offer.gift_name,
            offer.price,
            market_avg,
            discount,
        )

        if self.analyzer.is_profitable(discount):
            await self.notifier.send_notification(offer, round(market_avg, 2), discount)

    async def _periodic_maintenance(self) -> None:
        """Периодически очищает устаревшие данные (старше 7 дней)."""
        while not self._stop_event.is_set():
            try:
                self.database.cleanup_old_data(days=config.DATA_RETENTION_DAYS)
            except Exception:
                logger.exception("Ошибка при периодической очистке базы данных.")
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=config.UPDATE_INTERVAL
                )
            except asyncio.TimeoutError:
                continue

    async def _official_market_loop(self) -> None:
        """Периодически опрашивает официальный маркет подарков Telegram."""
        while not self._stop_event.is_set():
            paused = self.control_bot.is_paused if self.control_bot else False
            if self.client.is_connected() and not paused:
                try:
                    await self.parser.poll_official_market()
                except Exception:
                    logger.exception("Ошибка в цикле опроса официального маркета.")
            interval = (
                self.control_bot.poll_interval
                if self.control_bot
                else config.MARKET_POLL_INTERVAL
            )
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=interval
                )
            except asyncio.TimeoutError:
                continue

    def request_shutdown(self) -> None:
        """Сигнализирует о корректном завершении работы (graceful shutdown)."""
        logger.info("Получен сигнал завершения работы...")
        self._stop_event.set()

    async def run(self) -> None:
        """Запускает бота в бесконечном цикле с автоматическим переподключением."""
        self.parser.register_handlers()
        if self.control_bot is not None:
            await self.control_bot.start()
        self._maintenance_task = asyncio.create_task(self._periodic_maintenance())
        self._market_poll_task = asyncio.create_task(self._official_market_loop())

        while not self._stop_event.is_set():
            try:
                logger.info("Подключение к Telegram API...")
                await self.client.start(phone=config.PHONE_NUMBER)
                logger.info("Бот успешно запущен и слушает каналы.")

                disconnect_task = asyncio.create_task(self.client.run_until_disconnected())
                stop_task = asyncio.create_task(self._stop_event.wait())

                done, pending = await asyncio.wait(
                    {disconnect_task, stop_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()

                if not self._stop_event.is_set():
                    logger.warning(
                        "Соединение с Telegram разорвано. Переподключение через %d сек...",
                        config.RECONNECT_DELAY_SECONDS,
                    )
                    await asyncio.sleep(config.RECONNECT_DELAY_SECONDS)
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception(
                    "Критическая ошибка в основном цикле. Повтор через %d сек...",
                    config.RECONNECT_DELAY_SECONDS,
                )
                await asyncio.sleep(config.RECONNECT_DELAY_SECONDS)

        await self.shutdown()

    async def shutdown(self) -> None:
        """Корректно останавливает фоновые задачи, клиент Telegram и БД."""
        for task in (self._maintenance_task, self._market_poll_task):
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        if self.control_bot is not None:
            await self.control_bot.disconnect()

        if self.client.is_connected():
            await self.client.disconnect()

        self.database.close()
        logger.info("Бот полностью остановлен.")


def main() -> None:
    """Точка входа приложения."""
    setup_logging()
    controller = BotController()

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, controller.request_shutdown)
        except NotImplementedError:
            # На Windows add_signal_handler не поддерживается для ProactorEventLoop
            signal.signal(sig, lambda *_: controller.request_shutdown())

    try:
        loop.run_until_complete(controller.run())
    except KeyboardInterrupt:
        controller.request_shutdown()
        loop.run_until_complete(controller.shutdown())
    finally:
        loop.close()


if __name__ == "__main__":
    main()
