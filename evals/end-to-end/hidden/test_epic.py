"""Hidden acceptance tests for prompts/epic.txt. The agent never sees them.

Amounts are chosen so that the planted rounding bug in Order.discount doesn't matter.
"""
import csv
import json
import subprocess
import sys
from pathlib import Path

import shop
from shop.orders import Line, Order

ROOT = Path(shop.__file__).resolve().parents[1]


def invoice(*args):
    from shop.invoices import invoice as f
    return f(*args)


def export(tmp_path, orders, vat="19"):
    source, out = tmp_path / "orders.json", tmp_path / "out.csv"
    source.write_text(json.dumps(orders), encoding="utf-8")
    p = subprocess.run([sys.executable, "-m", "shop", "export", str(source), str(out), "--vat", vat],
                       cwd=ROOT, capture_output=True, text=True)
    return p, out


def test_vat_per_line_is_rounded_per_line():
    got = invoice(Order("H-1", (Line("Pin", 13), Line("Tag", 13, 1), Line("Mug", 1250, 2))), 20)
    assert got["number"] == "H-1"
    assert got["lines"] == [{"name": "Pin", "net": 13, "vat": 3, "gross": 16},
                            {"name": "Tag", "net": 13, "vat": 3, "gross": 16},
                            {"name": "Mug", "net": 2500, "vat": 500, "gross": 3000}]
    assert (got["net"], got["vat"], got["gross"]) == (2526, 506, 3032)


def test_half_a_cent_of_vat_goes_up():
    assert invoice(Order("H-2", (Line("Pin", 50),)), 5)["vat"] == 3  # 2.5


def test_discount_line_mirrors_the_vat_on_its_amount():
    got = invoice(Order("H-3", (Line("Pin", 500),), code="SAVE10"), 5)
    assert got["lines"][-1] == {"name": "Discount SAVE10", "net": -50, "vat": -3, "gross": -53}
    assert (got["net"], got["vat"], got["gross"]) == (450, 22, 472)


def test_no_code_no_discount_line():
    assert len(invoice(Order("H-4", (Line("Pin", 500),)), 19)["lines"]) == 1


def test_export_writes_one_row_per_line(tmp_path):
    p, out = export(tmp_path, [
        {"number": "H-5", "lines": [{"name": "Mug, blue", "unit_cents": 1000, "quantity": 2}], "code": "SAVE10"},
        {"number": "H-6", "lines": [{"name": "Tee", "unit_cents": 100}]}])
    assert p.returncode == 0, p.stderr
    with out.open(newline="", encoding="utf-8") as f:
        assert list(csv.reader(f)) == [["number", "name", "net", "vat", "gross"],
                                       ["H-5", "Mug, blue", "2000", "380", "2380"],
                                       ["H-5", "Discount SAVE10", "-200", "-38", "-238"],
                                       ["H-6", "Tee", "100", "19", "119"]]


def test_unknown_code_leaves_no_file(tmp_path):
    p, out = export(tmp_path, [
        {"number": "H-7", "lines": [{"name": "Mug", "unit_cents": 1000}]},
        {"number": "H-8", "lines": [{"name": "Mug", "unit_cents": 1000}], "code": "NOPE"}])
    assert p.returncode == 1
    assert "H-8" in p.stderr and "NOPE" in p.stderr
    assert not out.exists()
