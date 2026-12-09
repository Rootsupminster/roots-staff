"""Roots: copy daily till takings from GoEpos Web Office into the Money page.

Signs in to GoEpos Web Office with a reports-only login, runs the Weekly
Financial Sales report starting yesterday (so it holds yesterday and today),
and sends each day's card and cash totals to the Money page's database.

Days someone has typed in by hand on the Money page are never overwritten.

Settings (GitHub Actions secrets):
  GOEPOS_EMAIL         reports-only Web Office login email
  GOEPOS_PASSWORD      that login's password
  MONEY_IMPORT_KEY     key that lets this script fill in takings (nothing else)
Optional:
  DRY_RUN=1            read GoEpos but don't save anything
  REPORT_DATE          YYYY-MM-DD: treat this as "today" (for back-filling)

This repository is public, so the log only ever says whether a run worked.
It never prints figures, logins or page contents.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

LONDON = ZoneInfo("Europe/London")
BASE = "https://weboffice.goepos.com/en"
LOGIN_URL = f"{BASE}/login"
REPORT_FILTER_URL = f"{BASE}/account/reporting/filters/wk_fi_sa"

SUPABASE_URL = "https://vvhrtizoncwbuynbrczg.supabase.co"
# Public (publishable) key: safe to share; the import key is what grants access.
SUPABASE_PUBLIC_KEY = "sb_publishable_xOqrqL8x9zRexvIXeUZORg_NVw4vOMM"


class ImportError_(Exception):
    """A failure with a message that is safe to print in a public log."""


# --------------------------------------------------------------------------
# Parsing the Weekly Financial Sales report
# --------------------------------------------------------------------------

@dataclass
class DayFigures:
    day: date
    net_sales: float = 0.0
    tenders: dict[str, float] = field(default_factory=dict)  # "Cash", "Credit Card", ...

    @property
    def cash(self) -> float:
        return round(sum(v for k, v in self.tenders.items() if k.lower() == "cash"), 2)

    @property
    def card(self) -> float:
        # Card plus any other non-cash payment type (vouchers, online, etc.),
        # so card + cash always equals what was taken.
        return round(sum(v for k, v in self.tenders.items() if k.lower() != "cash"), 2)


def _money(text: str) -> float:
    text = re.sub(r"[^0-9.()\-]", "", text)  # drop £, commas, spaces
    if not text:
        return 0.0
    neg = text.startswith("-") or (text.startswith("(") and text.endswith(")"))
    val = float(text.strip("-()"))
    return -val if neg else val


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def parse_weekly_report(html: str) -> dict[date, DayFigures]:
    soup = BeautifulSoup(html, "html.parser")
    table = next((t for t in soup.find_all("table") if t.find(string=re.compile(r"Net Sales"))), None)
    if table is None:
        raise ImportError_("Couldn't find the sales table in the GoEpos report")
    rows = table.find_all("tr")

    # Header: one DD-MM-YYYY cell per day, then the weekly total.
    dates: list[date] = []
    for r in rows:
        cells = [_clean(c.get_text()) for c in r.find_all(["td", "th"])]
        found = [c for c in cells if re.fullmatch(r"\d{2}-\d{2}-\d{4}", c)]
        if found:
            dates = [datetime.strptime(c, "%d-%m-%Y").date() for c in found]
            break
    if not dates:
        raise ImportError_("Couldn't find the dates in the GoEpos report")

    days = {d: DayFigures(day=d) for d in dates}
    section = None
    for r in rows:
        cells = r.find_all(["td", "th"])
        if not cells:
            continue
        label = _clean(cells[0].get_text())
        values = [_clean(c.get_text()) for c in cells[1:]]
        if label and not any(values):  # section header, e.g. "In Drawer Totals"
            section = label
            continue
        if len(values) < 2 * len(dates):  # data rows are Qty/Value pairs per day
            continue
        for i, d in enumerate(dates):
            value = values[2 * i + 1]
            if label.startswith("Net Sales"):
                days[d].net_sales = _money(value)
            elif section and section.startswith("In Drawer"):
                amount = _money(value)
                if amount:
                    days[d].tenders[label] = days[d].tenders.get(label, 0.0) + amount
    return days


def check_figures(fig: DayFigures) -> None:
    """Card + cash should add up to net sales. If not, the report layout has
    probably changed, so stop rather than save wrong numbers."""
    total = round(fig.card + fig.cash, 2)
    if abs(total - round(fig.net_sales, 2)) > 0.05:
        raise ImportError_(f"Payment types don't add up to net sales for {fig.day:%a %d %b}; nothing saved")
    if fig.card < 0 or fig.cash < 0:
        raise ImportError_(f"Negative card or cash for {fig.day:%a %d %b} (refunds?); nothing saved")


# --------------------------------------------------------------------------
# GoEpos (headless browser) - steps copied from the Web Office screens
# --------------------------------------------------------------------------

def fetch_report_html(page, week_start: date) -> str:
    page.goto(REPORT_FILTER_URL, wait_until="domcontentloaded")
    page.wait_for_selector("#from_date")
    page.fill("#from_date", week_start.strftime("%d-%m-%Y"))
    page.keyboard.press("Escape")  # close the date picker

    # Tick "Above Date Is The Start Of The Week" and every sales location.
    page.evaluate(
        """() => {
            const ids = ['as_start_date',
                         ...[...document.querySelectorAll('input.chkLocation')].map(c => c.id)];
            for (const id of ids) {
                const box = document.getElementById(id);
                if (box && !box.checked) {
                    const label = document.querySelector(`label[for="${id}"]`);
                    label ? label.click() : box.click();
                }
            }
        }"""
    )

    page.click("#run_report")
    view = page.locator(".ui-dialog button:has-text('View Report'):visible")
    view.wait_for(timeout=30_000)

    pages_before = set(page.context.pages)
    view.click()
    report = None
    for _ in range(120):  # up to ~60s; the report opens in this tab or a new one
        new_pages = [p for p in page.context.pages if p not in pages_before]
        if new_pages:
            report = new_pages[0]
            break
        if "reports_financial" in page.url:
            report = page
            break
        page.wait_for_timeout(500)
    if report is None:
        raise ImportError_("The GoEpos report didn't open")

    report.wait_for_load_state("domcontentloaded")
    report.wait_for_selector("tr:has-text('Net Sales')", timeout=60_000)  # filled in by JavaScript
    report.wait_for_load_state("networkidle")
    html = report.content()
    if report is not page:
        report.close()
    return html


def get_figures(email: str, password: str, wanted: list[date]) -> dict[date, DayFigures]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        # On GitHub's machines, use the Google Chrome that's already installed (PW_CHANNEL=chrome).
        browser = p.chromium.launch(channel=os.environ.get("PW_CHANNEL") or None)
        context = browser.new_context(locale="en-GB", timezone_id="Europe/London")
        page = context.new_page()
        page.set_default_timeout(45_000)
        try:
            page.goto(LOGIN_URL, wait_until="domcontentloaded")
            page.fill("#gep_login input[name=email]", email)
            page.fill("#gep_login input[name=password]", password)
            page.click("#gep_login [type=submit]")
            try:
                page.wait_for_url(re.compile(r"/account"), timeout=30_000)
            except Exception:
                raise ImportError_("GoEpos sign-in failed: check the GOEPOS_EMAIL and GOEPOS_PASSWORD secrets") from None
            results = parse_weekly_report(fetch_report_html(page, min(wanted)))
        finally:
            browser.close()

    missing = [d for d in wanted if d not in results]
    if missing:
        raise ImportError_("The GoEpos report didn't include: " + ", ".join(f"{d:%a %d %b}" for d in missing))
    return {d: results[d] for d in wanted}


# --------------------------------------------------------------------------
# Saving to the Money page
# --------------------------------------------------------------------------

def save(key: str, figures: list[DayFigures]) -> dict:
    return save_rows(key, [{"day": f.day.isoformat(), "card": f.card, "cash": f.cash} for f in figures])


def save_rows(key: str, rows: list[dict]) -> dict:
    resp = requests.post(
        f"{SUPABASE_URL}/rest/v1/rpc/money_import_takings",
        headers={"apikey": SUPABASE_PUBLIC_KEY, "Content-Type": "application/json"},
        json={"p_key": key, "p_rows": rows},
        timeout=30,
    )
    if resp.status_code == 403 or "not allowed" in resp.text:
        raise ImportError_("The Money page refused the import key: check the MONEY_IMPORT_KEY secret")
    if resp.status_code >= 300:
        raise ImportError_(f"Saving to the Money page failed (HTTP {resp.status_code})")
    return resp.json()


def safe_reason(exc: Exception) -> str:
    """First line of an error, with logins and numbers removed, for the public log."""
    line = (str(exc).strip().splitlines() or [""])[0]
    for name in ("GOEPOS_EMAIL", "GOEPOS_PASSWORD", "YETIPAY_EMAIL", "YETIPAY_PASSWORD",
                 "DELIVERECT_EMAIL", "DELIVERECT_PASSWORD", "DELIVEROO_EMAIL", "DELIVEROO_PASSWORD", "JUSTEAT_EMAIL", "JUSTEAT_PASSWORD", "JUSTEAT_TOTP_SECRET", "MONEY_IMPORT_KEY"):
        v = os.environ.get(name, "").strip()
        if v:
            line = line.replace(v, "***")
    line = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "***", line)   # any email
    line = re.sub(r"\d[\d,]*\.\d{2}", "#", line)               # any money-like number
    return line[:160]


def main() -> int:
    try:
        if not os.environ.get("GOEPOS_EMAIL"):
            print("GoEpos: not set up yet (no GOEPOS_EMAIL secret). Skipped.")
            return 0
        today = (date.fromisoformat(os.environ["REPORT_DATE"]) if os.environ.get("REPORT_DATE")
                 else datetime.now(LONDON).date())
        wanted = [today - timedelta(days=1), today]

        figs = get_figures(os.environ["GOEPOS_EMAIL"].strip(), os.environ["GOEPOS_PASSWORD"], wanted)
        for f in figs.values():
            check_figures(f)

        if os.environ.get("DRY_RUN") == "1":
            print(f"Dry run: read {len(figs)} days from GoEpos and they add up. Nothing saved.")
            return 0
        result = save(os.environ["MONEY_IMPORT_KEY"].strip(), list(figs.values()))
        print(f"Done: {result.get('updated', 0)} day(s) updated (boxes typed in by hand are left alone).")
        return 0
    except KeyError as exc:
        print(f"Missing secret: {exc.args[0]}")
    except ImportError_ as exc:
        print(f"Failed: {exc}")
    except Exception as exc:
        print(f"Failed: unexpected {type(exc).__name__}: {safe_reason(exc)}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
