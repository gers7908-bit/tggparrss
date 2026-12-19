"""Модуль анализа рыночных цен и расчёта выгодности предложений."""

import logging

import config

logger = logging.getLogger(__name__)


class PriceAnalyzer:
    """Анализатор цен: расчёт скидки и фильтрация по заданному диапазону."""

    def __init__(
        self,
        min_discount: float = config.MIN_DISCOUNT,
        max_discount: float = config.MAX_DISCOUNT,
    ) -> None:
        """Инициализирует пороги минимальной и максимальной скидки."""
        self.min_discount = float(min_discount)
        self.max_discount = float(max_discount)

    @staticmethod
    def calculate_discount(new_price: float, market_price: float) -> float:
        """Рассчитывает процент скидки относительно рыночной цены."""
        if market_price <= 0 or new_price < 0:
            return 0.0
        discount = ((market_price - new_price) / market_price) * 100.0
        return round(discount, 2)

    def is_profitable(self, discount_percent: float) -> bool:
        """
        Проверяет, попадает ли скидка в выгодный диапазон (по умолчанию 50–75%).

        - Скидка > max_discount (75%): игнорируется как возможный скам или ошибка.
        - Скидка < min_discount (50%): игнорируется как недостаточно выгодное (неликвид).
        """
        if discount_percent > self.max_discount:
            logger.warning(
                "Предложение проигнорировано (подозрение на скам/ошибку): скидка %.2f%% > %.2f%%.",
                discount_percent,
                self.max_discount,
            )
            return False

        if discount_percent < self.min_discount:
            logger.debug(
                "Предложение проигнорировано (недостаточная скидка): %.2f%% < %.2f%%.",
                discount_percent,
                self.min_discount,
            )
            return False

        return True
