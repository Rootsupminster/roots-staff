"""Roots: copy Yetipay's end-of-day card totals into the Money page.

Yetipay closes each trading day (02:00 to 01:59) with an automatic end-of-day
report at 2am. This signs in to Yetipay Basecamp, opens End of day reports for
the Roots site and reads the totals for recent completed days. Those become the
card figure on the Money page (the till's own card figure is kept alongside, so
the page can flag any day where they differ).

It only reads. It never presses "Run a report" (a manual report would split
the day in Yetipay's list).

Settings (GitHub Actions secrets):
  YETIPAY_EMAIL, YETIPAY_PASSWORD   a non-admin Basecamp login with access to Roots
  MONEY_IMPORT_KEY                  same key as the GoEpos import
Optional:
  YETIPAY_SITE   site name to read (default "Roots")
  DAYS_BACK      how many completed days to send (default 3)
  DRY_RUN=1      read Yetipay but don't save anything

Public repository: the log only says whether a run worked, never figures.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import date, datetime, timedelta

from import_takings import LONDON, ImportError_, safe_reason, save_rows

BASECAMP = "https://basecamp.yetipay.me"
EOD_URL = f"{BASECAMP}/eod-reports"

ENTRY = re.compile(
    r"Start:\s*(\d{1,2} \w{3} \d{4}),\s*(\d{2}:\d{2})\s*"
    r"End:\s*(\d{1,2} \w{3} \d{4}),\s*(\d{2}:\d{2})\s*"
    r"Total\s*(-?)£\s*([\d,]+\.\d{2})",
    re.S,
)


def parse_eod_text(text: str, now: datetime) -> dict[date, float]:
    """Totals per trading day from the End of day reports page text.

    A trading day runs 02:00-01:59, so the day is the start date (a start
    before 02:00 belongs to the day before). If someone ran a manual report
    mid-day, the day appears as two entries; they're added together.
    Only entries that have ended are counted.
    """
    totals: dict[date, float] = {}
    for s_day, s_time, e_day, e_time, neg, amount in ENTRY.findall(text):
        start = datetime.strptime(f"{s_day} {s_time}", "%d %b %Y %H:%M").replace(tzinfo=LONDON)
        end = datetime.strptime(f"{e_day} {e_time}", "%d %b %Y %H:%M").replace(tzinfo=LONDON)
        if end > now:
            continue
        trading_day = (start - timedelta(hours=2)).date()
        value = float(amount.replace(",", "")) * (-1 if neg else 1)
        totals[trading_day] = round(totals.get(trading_day, 0.0) + value, 2)
    return totals


def complete_days(totals: dict[date, float], text: str, now: datetime) -> dict[date, float]:
    """Drop a day whose last entry ends before 02:00 of the next day: that day
    was split by a manual report and its automatic 2am report isn't in yet."""
    last_end: dict[date, datetime] = {}
    for s_day, s_time, e_day, e_time, _neg, _amount in ENTRY.findall(text):
        start = datetime.strptime(f"{s_day} {s_time}", "%d %b %Y %H:%M").replace(tzinfo=LONDON)
        end = datetime.strptime(f"{e_day} {e_time}", "%d %b %Y %H:%M").replace(tzinfo=LONDON)
        if end > now:
            continue
        d = (start - timedelta(hours=2)).date()
        last_end[d] = max(last_end.get(d, end), end)
    out = {}
    for d, v in totals.items():
        close = datetime.combine(d + timedelta(days=1), datetime.min.time(), LONDON).replace(hour=2)
        if last_end.get(d) and last_end[d] >= close:
            out[d] = v
    return out


def where(page) -> str:
    """Which screen we're on, for the public log: the page address and headings
    (never figures or form contents)."""
    try:
        path = page.url.split("?")[0].replace(BASECAMP, "") or "/"
        heads = page.locator("h1, h2, h3").all_inner_texts()[:3]
        heads = [re.sub(r"[\d£,.]+", "#", h.strip())[:40] for h in heads if h.strip()]
        return f"page {path}" + (f", headings: {' / '.join(heads)}" if heads else "")
    except Exception:
        return "page unknown"


def read_eod_page(email: str, password: str, site: str) -> str:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        # On GitHub's machines, use the Google Chrome that's already installed (PW_CHANNEL=chrome).
        browser = p.chromium.launch(channel=os.environ.get("PW_CHANNEL") or None)
        context = browser.new_context(locale="en-GB", timezone_id="Europe/London")
        page = context.new_page()
        page.set_default_timeout(45_000)
        try:
            page.goto(EOD_URL, wait_until="domcontentloaded")
            # Signed out, Basecamp shows its sign-in form first (/signin).
            pw = page.locator("input[type=password]").first
            try:
                pw.wait_for(timeout=20_000)
            except Exception:
                raise ImportError_(f"Yetipay's sign-in page didn't appear ({where(page)})") from None
            page.get_by_label("Email").first.fill(email)
            pw.fill(password)
            page.get_by_role("button", name=re.compile(r"^\s*sign in\s*$", re.I)).click()
            try:
                page.wait_for_url(lambda u: "/signin" not in u, timeout=30_000)
            except Exception:
                raise ImportError_("Yetipay sign-in failed: check the YETIPAY_EMAIL and YETIPAY_PASSWORD secrets"
                                   f" ({where(page)})") from None

            if "/eod-reports" not in page.url:
                page.goto(EOD_URL, wait_until="domcontentloaded")
            try:
                page.get_by_text("End of day reports").first.wait_for(timeout=30_000)
            except Exception:
                raise ImportError_(f"Yetipay's end-of-day page didn't open ({where(page)})") from None

            # A login with several sites shows a "Choose a site" box; one with a single site may not.
            box = page.get_by_label("Choose a site")
            if box.count():
                if (box.first.input_value() or "").strip() != site:
                    box.first.click()
                    page.get_by_role("option", name=site, exact=True).click()
            try:
                page.get_by_text(re.compile(r"^\s*Total\s*$")).first.wait_for(timeout=30_000)
            except Exception:
                raise ImportError_(f"No end-of-day reports showed for the {site} site ({where(page)})") from None
            page.wait_for_timeout(1500)  # let the list finish loading
            text = page.locator("main").inner_text()
        finally:
            browser.close()
    if site not in text:
        raise ImportError_(f"Couldn't open the end-of-day reports for the {site} site")
    return text


def main() -> int:
    try:
        now = datetime.now(LONDON)
        manual = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        # Yetipay's reports appear at 2am, so morning runs are enough.
        if not manual and now.hour >= 13:
            print("Yetipay: afternoon run, nothing new to read. Skipped.")
            return 0
        if not os.environ.get("YETIPAY_EMAIL"):
            print("Yetipay: not set up yet (no YETIPAY_EMAIL secret). Skipped.")
            return 0

        site = os.environ.get("YETIPAY_SITE", "Roots").strip() or "Roots"
        days_back = int(os.environ.get("DAYS_BACK") or 3)
        text = read_eod_page(os.environ["YETIPAY_EMAIL"].strip(), os.environ["YETIPAY_PASSWORD"], site)
        totals = complete_days(parse_eod_text(text, now), text, now)
        first = now.date() - timedelta(days=days_back)
        rows = [{"day": d.isoformat(), "card": v, "from": "yetipay"}
                for d, v in sorted(totals.items()) if d >= first and v >= 0]
        if not rows:
            raise ImportError_("No finished end-of-day reports found for the last few days")
        if os.environ.get("DRY_RUN") == "1":
            print(f"Yetipay dry run: read {len(rows)} finished day(s). Nothing saved.")
            return 0
        result = save_rows(os.environ["MONEY_IMPORT_KEY"].strip(), rows)
        print(f"Yetipay: {result.get('updated', 0)} day(s) updated, "
              f"{result.get('kept_manual', 0)} kept as typed in by hand.")
        return 0
    except KeyError as exc:
        print(f"Yetipay: missing secret {exc.args[0]}")
    except ImportError_ as exc:
        print(f"Yetipay failed: {exc}")
    except Exception as exc:
        print(f"Yetipay failed: unexpected {type(exc).__name__}: {safe_reason(exc)}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
