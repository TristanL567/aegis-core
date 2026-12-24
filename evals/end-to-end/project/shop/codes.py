"""Discount codes and the percentage each one takes off."""

CODES = {"SAVE10": 10, "SPRING15": 15}


def percent_off(code):
    """The percentage a code takes off; 0 without a code. An unknown code is a ValueError."""
    if code is None:
        return 0
    if code not in CODES:
        raise ValueError(f"unknown discount code: {code}")
    return CODES[code]
