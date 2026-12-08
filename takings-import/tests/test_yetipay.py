"""Tests for reading Yetipay's End of day reports (made-up figures, same layout)."""

from datetime import date, datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "mock"))
import yetipay_cards as yc  # noqa: E402
from import_takings import LONDON  # noqa: E402
import yeti  # noqa: E402


def block(start, end, total, tips=None):
    b = f"07\nDEC\n2026\nRoots\nStart: {start}\nEnd: {end}\nTotal\n£{total}\n∑\nTotal sales\n£{total}\n"
    if tips is not None:
        b += f"TYPE\tCOUNT\tAMOUNT\n└ In person\t113\t£1.00\n└ MOTO\t3\t£1.00\n└ Payment links\t0\t£0.00\n└ Tips\t24\t£{tips}\nRefunds\t0\t- £0.00\nMC\n£1.00\n"
    return b


BLOCKS = [
    block("07 Dec 2026, 02:00", "08 Dec 2026, 02:00", "4,088.46", "136.57"),
    block("06 Dec 2026, 13:14", "07 Dec 2026, 02:00", "200.00", "5.00"),   # split by a manual report
    block("06 Dec 2026, 02:00", "06 Dec 2026, 13:14", "300.50", "0.50"),
    block("05 Dec 2026, 02:00", "05 Dec 2026, 18:00", "42.00", "1.00"),    # no 2am report yet
    block("04 Dec 2026, 02:00", "05 Dec 2026, 02:00", "99.00"),             # breakdown not opened
]
NOW = datetime(2026, 12, 8, 7, 17, tzinfo=LONDON)


def test_card_is_total_minus_tips():
    t = yc.day_totals(BLOCKS, NOW)
    assert t[date(2026, 12, 7)] == (3951.89, 136.57)


def test_split_day_is_added_up():
    assert yc.day_totals(BLOCKS, NOW)[date(2026, 12, 6)] == (495.00, 5.50)


def test_unfinished_or_unreadable_days_are_left_out():
    t = yc.day_totals(BLOCKS, NOW)
    assert date(2026, 12, 5) not in t   # no automatic 2am report
    assert date(2026, 12, 4) not in t   # tips couldn't be read: don't save a figure with tips in


def test_report_still_running_is_ignored():
    early = datetime(2026, 12, 8, 1, 30, tzinfo=LONDON)
    assert date(2026, 12, 7) not in yc.day_totals(BLOCKS, early)


# --- browser steps against the stand-in Basecamp (tests/mock/yeti.py) ---

@pytest.fixture(scope="module")
def mock_yeti():
    s = yeti.start(8798)
    yield "http://127.0.0.1:8798"
    s.shutdown()


@pytest.mark.parametrize("with_box", [False, True])
def test_reads_eod_page(mock_yeti, monkeypatch, with_box):
    yeti.STATE["with_box"] = with_box
    monkeypatch.setattr(yc, "BASECAMP", mock_yeti)
    monkeypatch.setattr(yc, "EOD_URL", mock_yeti + "/eod-reports")
    blocks = yc.read_eod_page("reports@example.com", "right", "Roots", cards_wanted=6)
    t = yc.day_totals(blocks, NOW)
    assert t[date(2026, 12, 7)] == (1100.00, 11.11)
    assert t[date(2026, 12, 6)] == (495.00, 5.50)


def test_wrong_password_is_reported(mock_yeti, monkeypatch):
    monkeypatch.setattr(yc, "BASECAMP", mock_yeti)
    monkeypatch.setattr(yc, "EOD_URL", mock_yeti + "/eod-reports")
    with pytest.raises(yc.ImportError_, match="sign-in failed"):
        yc.read_eod_page("reports@example.com", "wrong", "Roots")
