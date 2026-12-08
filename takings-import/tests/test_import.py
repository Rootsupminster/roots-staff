"""Tests for the GoEpos report parsing (made-up figures, same layout as Web Office)."""

from datetime import date
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import import_takings as it  # noqa: E402

REPORT = """
<html><body>
<h2>Weekly Financial Sales</h2>
<table>
  <tr><td></td><td colspan=2>07-12-2026</td><td colspan=2>08-12-2026</td><td colspan=2>WEEKLY TOTAL</td></tr>
  <tr><td></td><td>Qty</td><td>Value</td><td>Qty</td><td>Value</td><td>Qty</td><td>Value</td></tr>
  <tr><td>Sales</td><td></td><td></td><td></td><td></td><td></td><td></td></tr>
  <tr><td>Gross Sales</td><td>40</td><td>£1,400.00</td><td>12</td><td>£520.50</td><td>52</td><td>£1,920.50</td></tr>
  <tr><td>Net Sales (Orders Paid For)</td><td>38</td><td>£1,350.75</td><td>12</td><td>£520.50</td><td>50</td><td>£1,871.25</td></tr>
  <tr><td>Covers</td><td>45</td><td></td><td>14</td><td></td><td>59</td><td></td></tr>
  <tr><td>In Drawer Totals</td><td></td><td></td><td></td><td></td><td></td><td></td></tr>
  <tr><td>Cash</td><td>9</td><td>£210.25</td><td>3</td><td>£60.00</td><td>12</td><td>£270.25</td></tr>
  <tr><td>Credit Card</td><td>28</td><td>£1,120.50</td><td>9</td><td>£460.50</td><td>37</td><td>£1,581.00</td></tr>
  <tr><td>Voucher</td><td>1</td><td>£20.00</td><td>0</td><td>£0.00</td><td>1</td><td>£20.00</td></tr>
  <tr><td>Discounts</td><td></td><td></td><td></td><td></td><td></td><td></td></tr>
  <tr><td>Staff Discount</td><td>2</td><td>-£15.00</td><td>0</td><td>£0.00</td><td>2</td><td>-£15.00</td></tr>
</table>
</body></html>
"""


def test_parses_both_days():
    days = it.parse_weekly_report(REPORT)
    assert sorted(days) == [date(2026, 12, 7), date(2026, 12, 8)]
    mon, tue = days[date(2026, 12, 7)], days[date(2026, 12, 8)]
    assert mon.net_sales == 1350.75
    assert mon.cash == 210.25
    assert mon.card == 1140.50  # card + voucher
    assert tue.cash == 60.00 and tue.card == 460.50
    # discounts section is not a payment type
    assert "Staff Discount" not in mon.tenders


def test_card_plus_cash_matches_net_sales():
    for f in it.parse_weekly_report(REPORT).values():
        it.check_figures(f)  # does not raise


def test_mismatch_is_refused():
    f = it.DayFigures(day=date(2026, 12, 8), net_sales=500, tenders={"Cash": 100, "Credit Card": 300})
    with pytest.raises(it.ImportError_):
        it.check_figures(f)


def test_missing_table_is_refused():
    with pytest.raises(it.ImportError_):
        it.parse_weekly_report("<html><body>Sign in</body></html>")


def test_failure_messages_never_contain_figures(capsys, monkeypatch):
    monkeypatch.setenv("GOEPOS_EMAIL", "x")
    monkeypatch.setenv("GOEPOS_PASSWORD", "y")
    monkeypatch.setenv("MONEY_IMPORT_KEY", "k")

    def fake_get(email, password, wanted):
        return {d: it.DayFigures(day=d, net_sales=999.99, tenders={"Cash": 1.11, "Credit Card": 2.22}) for d in wanted}

    monkeypatch.setattr(it, "get_figures", fake_get)
    assert it.main() == 1
    out = capsys.readouterr().out
    assert "999" not in out and "1.11" not in out and "2.22" not in out
    assert "don't add up" in out
