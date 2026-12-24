"""Hidden acceptance tests for prompts/bug.txt. The agent never sees them."""
import pytest

from shop.orders import Line, Order


@pytest.mark.parametrize("cents, code, discount", [
    (5997, "SAVE10", 600),    # the report: 599.7
    (1005, "SAVE10", 101),    # exactly half a cent goes up
    (1004, "SAVE10", 100),    # 100.4 goes down
    (1003, "SPRING15", 150),  # 150.45 goes down
    (1010, "SPRING15", 152),  # 151.5 goes up
    (2000, "SAVE10", 200),
    (0, "SAVE10", 0),
])
def test_discount_is_rounded_half_up(cents, code, discount):
    order = Order("H-1", (Line("Poster", cents),), code=code)
    assert (order.discount(), order.total()) == (discount, cents - discount)


def test_the_reported_order():
    assert Order("H-2", (Line("Poster", 1999, 3),), code="SAVE10").total() == 5397
