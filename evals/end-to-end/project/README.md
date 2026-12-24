# shop

Order totals for a small web shop. Standard library only.

- All amounts are whole cents (`int`). Percentages are whole numbers.
- A computed amount is rounded to the nearest cent, half a cent up.
- `shop/orders.py` has the order and its total; `shop/codes.py` the discount
  codes.

Run the tests with `python -m pytest`.
