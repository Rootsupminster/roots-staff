"""Tests for reading Deliverect's weekly Revenue table (made-up figures)."""
from datetime import date
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "mock"))
import deliverect_sales as ds  # noqa: E402
import deliv  # noqa: E402


def test_parse_week():
    w = {"range": "11/30/2026 - 12/06/2026", "heads": [f"x{i}" for i in range(7)],
         "sums": [0, 0, 157.15, 303.78, 1086.32, 575.4, 0], "cells": 168, "empty": False}
    days = ds.parse_week(w)
    assert days[date(2026, 12, 2)] == 157.15 and days[date(2026, 12, 4)] == 1086.32
    assert days[date(2026, 12, 6)] == 0


def test_half_loaded_table_is_refused():
    w = {"range": "11/30/2026 - 12/06/2026", "heads": [f"x{i}" for i in range(7)],
         "sums": [0] * 7, "cells": 40, "empty": False}
    with pytest.raises(ds.ImportError_):
        ds.parse_week(w)


@pytest.fixture(scope="module")
def mock_deliv():
    s = deliv.start(8797)
    yield "http://127.0.0.1:8797"
    s.shutdown()


def test_reads_this_week_and_last(mock_deliv, monkeypatch):
    monkeypatch.setattr(ds, "ORDERS_URL", mock_deliv + "/dashboard/orders")
    monkeypatch.setattr(ds, "SIGNED_IN", re.compile(r"^" + re.escape(mock_deliv) + r"/dashboard"))
    weeks = ds.read_weeks("reports@example.com", "right", weeks=2)
    d = {}
    for w in weeks:
        d.update(ds.parse_week(w))
    assert d[date(2026, 12, 9)] == 101.5 and d[date(2026, 12, 10)] == 202.25
    assert d[date(2026, 12, 4)] == 30


def test_wrong_password_is_reported(mock_deliv, monkeypatch):
    monkeypatch.setattr(ds, "ORDERS_URL", mock_deliv + "/dashboard/orders")
    monkeypatch.setattr(ds, "SIGNED_IN", re.compile(r"^" + re.escape(mock_deliv) + r"/dashboard"))
    with pytest.raises(ds.ImportError_, match="sign-in failed"):
        ds.read_weeks("reports@example.com", "wrong", weeks=1)
