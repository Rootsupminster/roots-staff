"""Roots: copy delivery sales from Deliverect into the Money page's Deliveries column.

Signs in to Deliverect (frontend.deliverect.com), opens Analytics > Orders, switches
the weekly day-by-hour table to Revenue, and adds up each day's column for this week
and last week. Yesterday's and today's totals are sent to the Money page.

Deliverect's "Revenue" is what customers paid for successful orders on every channel
(Deliveroo, Uber Eats, Just Eat, storekit): it includes VAT and the channels' own fees,
before their commission is taken off.

Settings (GitHub Actions secrets):
  DELIVERECT_EMAIL, DELIVERECT_PASSWORD   a Deliverect login that can see Analytics
  MONEY_IMPORT_KEY                        same key as the other imports
Optional:
  DRY_RUN=1   read Deliverect but don't save anything

Public repository: the log only says whether a run worked, never figures.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import date, datetime, timedelta

from import_takings import LONDON, ImportError_, safe_reason, save_rows

APP = "https://frontend.deliverect.com"
ORDERS_URL = f"{APP}/dashboard/orders"
SIGNED_IN = re.compile(r"^https://frontend\.deliverect\.com/")

# Runs inside the page: add up each day's column of the weekly Revenue table.
READ_WEEK_JS = r"""() => {
  const leaf = re => [...document.querySelectorAll('*')].filter(e => e.children.length === 0 && re.test(e.textContent.trim()));
  const range = (document.querySelector('.week-selector__date') || {}).textContent || '';
  const heads = leaf(/^\w{3} \(\w{3} \d+\)$/);
  const cells = leaf(/^£[\d,]+\.\d{2}$/);
  const xs = heads.map(h => { const r = h.getBoundingClientRect(); return r.left + r.width / 2; });
  const sums = heads.map(() => 0);
  cells.forEach(c => {
    const r = c.getBoundingClientRect(), cx = r.left + r.width / 2;
    let bi = 0, bd = 1e9;
    xs.forEach((x, i) => { const d = Math.abs(x - cx); if (d < bd) { bd = d; bi = i; } });
    sums[bi] += parseFloat(c.textContent.replace(/[£,]/g, ''));
  });
  const empty = /No data found/i.test(document.body.innerText);
  return { range: range.trim(), heads: heads.map(h => h.textContent.trim()), sums, cells: cells.length, empty };
}"""


def parse_week(week: dict) -> dict[date, float]:
    """{'range': '11/30/2026 - 12/06/2026', 'heads': ['Mon (Nov 30)', ...], 'sums': [...]}"""
    m = re.fullmatch(r"(\d\d)/(\d\d)/(\d{4}) - (\d\d)/(\d\d)/(\d{4})", week.get("range", ""))
    if not m:
        raise ImportError_("Couldn't read the week shown in Deliverect")
    monday = date(int(m[3]), int(m[1]), int(m[2]))
    if len(week.get("heads", [])) != 7:
        raise ImportError_("Deliverect's daily table didn't show 7 days")
    if not week.get("empty") and week.get("cells", 0) < 7 * 24:
        raise ImportError_("Deliverect's daily table didn't finish loading")
    return {monday + timedelta(days=i): round(v, 2) for i, v in enumerate(week["sums"])}


def read_weeks(email: str, password: str, weeks: int = 2) -> list[dict]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get("PW_CHANNEL") or None)
        context = browser.new_context(locale="en-GB", timezone_id="Europe/London", viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.set_default_timeout(45_000)
        try:
            page.goto(ORDERS_URL, wait_until="domcontentloaded")
            try:
                page.get_by_label("Email address").first.wait_for(timeout=30_000)
            except Exception:
                raise ImportError_(f"Deliverect's sign-in page didn't appear ({where(page)})") from None
            page.get_by_label("Email address").first.fill(email)
            page.locator("input[type=password]").first.fill(password)
            page.get_by_role("button", name="Continue", exact=True).click()
            try:
                page.wait_for_url(SIGNED_IN, timeout=45_000)
            except Exception:
                if page.get_by_text(re.compile(r"code|verify|authenticat", re.I)).count():
                    raise ImportError_("Deliverect asked for a verification code, so it can't be read automatically") from None
                raise ImportError_("Deliverect sign-in failed: check the DELIVERECT_EMAIL and DELIVERECT_PASSWORD secrets"
                                   f" ({where(page)})") from None

            if "/dashboard/orders" not in page.url:
                page.goto(ORDERS_URL, wait_until="domcontentloaded")
            date_box = page.locator(".week-selector__date")
            try:
                date_box.wait_for(timeout=60_000)
            except Exception:
                raise ImportError_(f"Deliverect's Orders analytics didn't open ({where(page)})") from None
            date_box.scroll_into_view_if_needed()

            # Switch the weekly table from Orders to Revenue.
            panel = date_box.locator("xpath=ancestor::div[.//div[contains(@class,'list-select-filter-item__control')]][1]")
            panel.locator(".list-select-filter-item__control").first.click()
            page.locator(".list-select-filter-item__option", has_text=re.compile(r"^\s*Revenue\s*$")).first.click()

            out = []
            for i in range(weeks):
                out.append(wait_for_week(page))
                if i < weeks - 1:
                    page.locator(".week-selector__prev-week").click()
                    page.wait_for_timeout(500)
        finally:
            browser.close()
    return out


def wait_for_week(page) -> dict:
    """Read the table once it has loaded and stopped changing."""
    last = None
    for _ in range(80):  # up to ~20s
        page.wait_for_timeout(250)
        week = page.evaluate(READ_WEEK_JS)
        ready = week["empty"] or week["cells"] >= 7 * 24
        if ready and week == last:
            return week
        last = week
    return last


def where(page) -> str:
    try:
        path = page.url.split("?")[0]
        path = re.sub(r"^https://[^/]+", "", path) or "/"
        heads = [re.sub(r"[\d£,.]+", "#", h.strip())[:40] for h in page.locator("h1, h2").all_inner_texts()[:3] if h.strip()]
        return f"page {path}" + (f", headings: {' / '.join(heads)}" if heads else "")
    except Exception:
        return "page unknown"


def main() -> int:
    try:
        if not os.environ.get("DELIVERECT_EMAIL"):
            print("Deliverect: not set up yet (no DELIVERECT_EMAIL secret). Skipped.")
            return 0
        today = datetime.now(LONDON).date()
        weeks = read_weeks(os.environ["DELIVERECT_EMAIL"].strip(), os.environ["DELIVERECT_PASSWORD"])
        days: dict[date, float] = {}
        for w in weeks:
            days.update(parse_week(w))
        wanted = [today - timedelta(days=1), today]
        missing = [d for d in wanted if d not in days]
        if missing:
            raise ImportError_("Deliverect's table didn't include " + ", ".join(f"{d:%a %d %b}" for d in missing))
        rows = [{"day": d.isoformat(), "delivery": days[d], "from": "deliverect"} for d in wanted]
        print("Deliverect: read " + ", ".join(f"{d:%a %d %b}" for d in wanted))
        if os.environ.get("DRY_RUN") == "1":
            print("Deliverect dry run: nothing saved.")
            return 0
        result = save_rows(os.environ["MONEY_IMPORT_KEY"].strip(), rows)
        print(f"Deliverect: {result.get('updated', 0)} day(s) updated (boxes typed in by hand are left alone).")
        return 0
    except KeyError as exc:
        print(f"Deliverect: missing secret {exc.args[0]}")
    except ImportError_ as exc:
        print(f"Deliverect failed: {exc}")
    except Exception as exc:
        print(f"Deliverect failed: unexpected {type(exc).__name__}: {safe_reason(exc)}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
