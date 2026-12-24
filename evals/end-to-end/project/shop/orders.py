"""An order and what it costs, in cents."""
from dataclasses import dataclass

from shop.codes import percent_off


@dataclass(frozen=True)
class Line:
    name: str
    unit_cents: int
    quantity: int = 1

    @property
    def cents(self):
        return self.unit_cents * self.quantity


@dataclass(frozen=True)
class Order:
    number: str
    lines: tuple
    code: str | None = None

    def subtotal(self):
        return sum(line.cents for line in self.lines)

    def discount(self):
        return self.subtotal() * percent_off(self.code) // 100

    def total(self):
        return self.subtotal() - self.discount()
