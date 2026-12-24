import pytest

from shop.orders import Line, Order


def test_subtotal_adds_every_line():
    order = Order("A-1", (Line("Mug", 1250, 2), Line("Tea", 499)))
    assert order.subtotal() == 2999


def test_total_without_a_code_is_the_subtotal():
    assert Order("A-2", (Line("Mug", 1250),)).total() == 1250


def test_discount_code():
    order = Order("A-3", (Line("Mug", 1000, 2),), code="SAVE10")
    assert (order.discount(), order.total()) == (200, 1800)


def test_unknown_code():
    with pytest.raises(ValueError, match="NOPE"):
        Order("A-4", (Line("Mug", 1000),), code="NOPE").total()
