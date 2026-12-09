"""Synthetic integrations. No external API or credentials are used."""
from dataclasses import dataclass
from decimal import Decimal
from .models import IntegrationEvent


@dataclass(frozen=True)
class DemoItem:
    external_id: str
    name: str
    category: str
    price: Decimal
    quantities: tuple[int, int, int, int]


class MockMoySklad:
    def get_items(self):
        return (
            DemoItem("demo-001", "Чипсы картофельные", "Снеки", Decimal("149.00"), (8, 0, 4, 12)),
            DemoItem("demo-002", "Шоколад молочный", "Сладости", Decimal("119.00"), (4, 11, 0, 3)),
            DemoItem("demo-003", "Газировка лимонная", "Напитки", Decimal("89.00"), (0, 8, 6, 0)),
            DemoItem("demo-004", "Вода питьевая", "Напитки", Decimal("59.00"), (14, 3, 5, 1)),
            DemoItem("demo-005", "Печенье овсяное", "Сладости", Decimal("99.00"), (4, 0, 3, 7)),
            DemoItem("demo-006", "Крекеры", "Снеки", Decimal("79.00"), (0, 0, 0, 0)),
        )


class MockMessenger:
    """Stores only an operational event, never customer data or a message recipient."""
    def sync_completed(self, organization):
        IntegrationEvent.objects.create(organization=organization, kind="mock_sync_completed")
