"""Tests for reading Yetipay's End of day reports page (made-up figures, same layout)."""

from datetime import date, datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import yetipay_cards as yc  # noqa: E402
from import_takings import LONDON  # noqa: E402

PAGE = """
Roots
Choose a site
Run a report
07
DEC
2026

Roots

Start: 07 Dec 2026, 02:00

End: 08 Dec 2026, 02:00

Total

£1,111.11

06
DEC
2026

Roots

Start: 06 Dec 2026, 13:14

End: 07 Dec 2026, 02:00

Total

£200.00

06
DEC
2026

Roots

Start: 06 Dec 2026, 02:00

End: 06 Dec 2026, 13:14

Total

£300.50

05
DEC
2026

Roots

Start: 05 Dec 2026, 02:00

End: 05 Dec 2026, 18:00

Total

£42.00
"""

NOW = datetime(2026, 12, 8, 7, 17, tzinfo=LONDON)


def test_totals_per_trading_day():
    totals = yc.parse_eod_text(PAGE, NOW)
    assert totals[date(2026, 12, 7)] == 1111.11
    assert totals[date(2026, 12, 6)] == 500.50  # split by a manual report: added together


def test_day_not_closed_by_2am_report_is_left_out():
    # 5 Dec only has a manual report up to 18:00, no 2am report: not complete
    done = yc.complete_days(yc.parse_eod_text(PAGE, NOW), PAGE, NOW)
    assert date(2026, 12, 5) not in done
    assert done[date(2026, 12, 7)] == 1111.11 and done[date(2026, 12, 6)] == 500.50


def test_report_still_running_is_ignored():
    early = datetime(2026, 12, 8, 1, 30, tzinfo=LONDON)  # before 7 Dec's report closes
    assert date(2026, 12, 7) not in yc.parse_eod_text(PAGE, early)


# --- browser steps against the stand-in Basecamp (tests/mock/yeti.py) ---
import pytest  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "mock"))
import yeti  # noqa: E402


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
    text = yc.read_eod_page("reports@example.com", "right", "Roots")
    assert yc.parse_eod_text(text, NOW)[date(2026, 12, 7)] == 1111.11


def test_wrong_password_is_reported(mock_yeti, monkeypatch):
    monkeypatch.setattr(yc, "BASECAMP", mock_yeti)
    monkeypatch.setattr(yc, "EOD_URL", mock_yeti + "/eod-reports")
    with pytest.raises(yc.ImportError_, match="sign-in failed"):
        yc.read_eod_page("reports@example.com", "wrong", "Roots")
