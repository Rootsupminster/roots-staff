"""Runs the real browser steps against the stand-in Web Office in tests/mock."""
from datetime import date
import os, sys
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "mock"))
import import_takings as it  # noqa: E402
import server  # noqa: E402

pytest.importorskip("playwright")


@pytest.fixture(scope="module")
def mock_goepos():
    s = server.start(8799)
    yield "http://127.0.0.1:8799/en"
    s.shutdown()


def test_reads_yesterday_and_today(mock_goepos, monkeypatch):
    monkeypatch.setattr(it, "LOGIN_URL", mock_goepos + "/login")
    monkeypatch.setattr(it, "REPORT_FILTER_URL", mock_goepos + "/account/reporting/filters/wk_fi_sa")
    figs = it.get_figures("reports@example.com", "right", [date(2026, 12, 7), date(2026, 12, 8)])
    assert figs[date(2026, 12, 7)].card == 250.00 and figs[date(2026, 12, 7)].cash == 50.00
    assert figs[date(2026, 12, 8)].card == 130.00 and figs[date(2026, 12, 8)].cash == 20.50
    seen = server.STATE["seen"]
    assert seen["from_date"] == "07-12-2026" and seen.get("as_start_date") and seen.get("loc0")


def test_wrong_password_is_reported(mock_goepos, monkeypatch):
    monkeypatch.setattr(it, "LOGIN_URL", mock_goepos + "/login")
    with pytest.raises(it.ImportError_, match="sign-in failed"):
        it.get_figures("reports@example.com", "wrong", [date(2026, 12, 7)])
