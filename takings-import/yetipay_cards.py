"""Roots: copy Yetipay's end-of-day card totals into the Money page.

Yetipay closes each trading day (02:00 to 01:59) with an automatic end-of-day
report at 2am. This signs in to Yetipay Basecamp, opens End of day reports for
the Roots site, opens each recent day's Total sales breakdown and reads the
total and the card tips. Total minus tips (tips are the staff's, not takings)
becomes the card figure on the Money page (the till's own card figure is kept alongside, so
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
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from import_takings import LONDON, ImportError_, safe_reason, save_rows

BASECAMP = "https://basecamp.yetipay.me"
EOD_URL = f"{BASECAMP}/eod-reports"

HEAD = re.compile(
    r"Start:\s*(\d{1,2} \w{3} \d{4}),\s*(\d{2}:\d{2})\s*"
    r"End:\s*(\d{1,2} \w{3} \d{4}),\s*(\d{2}:\d{2})\s*"
    r"Total\s*(-?)£\s*([\d,]+\.\d{2})",
    re.S,
)
# Opened breakdown: "└ Tips   24   £136.57"
TIPS = re.compile(r"Tips\s+\d+\s+(-?)\s*£\s*([\d,]+\.\d{2})")


@dataclass
class Entry:
    day: date          # trading day (02:00 to 01:59)
    end: datetime
    total: float       # Yetipay's total, which includes card tips
    tips: float | None  # None if the breakdown couldn't be read


def _gbp(sign: str, amount: str) -> float:
    return float(amount.replace(",", "")) * (-1 if sign else 1)


def parse_block(block: str) -> Entry | None:
    """One report card's text (opened, with its Total sales breakdown)."""
    m = HEAD.search(block)
    if not m:
        return None
    s_day, s_time, e_day, e_time, neg, amount = m.groups()
    start = datetime.strptime(f"{s_day} {s_time}", "%d %b %Y %H:%M").replace(tzinfo=LONDON)
    end = datetime.strptime(f"{e_day} {e_time}", "%d %b %Y %H:%M").replace(tzinfo=LONDON)
    t = TIPS.search(block)
    return Entry(day=(start - timedelta(hours=2)).date(), end=end, total=_gbp(neg, amount),
                 tips=_gbp(*t.groups()) if t else None)


def describe(blocks: list[str], now: datetime) -> str:
    """Dates only, for the public log: what each opened report looked like."""
    parts = []
    for b in blocks:
        e = parse_block(b)
        if e is None:
            parts.append("unreadable card")
        else:
            state = "running" if e.end > now else ("tips ok" if e.tips is not None else "no tips shown")
            parts.append(f"{e.day:%d %b} ends {e.end:%d %b %H:%M} {state}")
    return "; ".join(parts) or "no cards"


def day_totals(blocks: list[str], now: datetime) -> dict[date, tuple[float, float]]:
    """(card takings without tips, tips) per finished trading day.

    A day split by a manual report appears as two entries: they're added up.
    A day is only used once its automatic 2am report is in (its last entry
    ends at 02:00 the next day), and only if every entry's tips could be read.
    """
    entries = [e for e in (parse_block(b) for b in blocks) if e and e.end <= now]
    out: dict[date, tuple[float, float]] = {}
    for d in sorted({e.day for e in entries}):
        es = [e for e in entries if e.day == d]
        close = datetime.combine(d + timedelta(days=1), datetime.min.time(), LONDON).replace(hour=2)
        if max(e.end for e in es) < close or any(e.tips is None for e in es):
            continue
        total = round(sum(e.total for e in es), 2)
        tips = round(sum(e.tips for e in es), 2)
        out[d] = (round(total - tips, 2), tips)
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


def read_eod_page(email: str, password: str, site: str, cards_wanted: int = 6) -> list[str]:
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

            # Open each recent day's report, then its "Total sales" line, to show the tips.
            cards = page.locator(".v-card").filter(has_text="Start:")
            blocks = []
            for i in range(min(cards_wanted, cards.count())):
                card = cards.nth(i)
                card.get_by_text("Start:").first.click()
                total_sales = card.get_by_text("Total sales").first
                total_sales.wait_for(timeout=15_000)
                tips_shown = card.get_by_text("Tips")
                if not (tips_shown.count() and tips_shown.first.is_visible()):
                    total_sales.click()
                    try:
                        card.get_by_text("Tips").first.wait_for(timeout=10_000)
                    except Exception:
                        pass  # that day is then skipped rather than saved with tips in
                blocks.append(card.inner_text())
        finally:
            browser.close()
    if not blocks or not any(site in b for b in blocks):
        raise ImportError_(f"Couldn't open the end-of-day reports for the {site} site")
    return blocks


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
        blocks = read_eod_page(os.environ["YETIPAY_EMAIL"].strip(), os.environ["YETIPAY_PASSWORD"], site,
                               cards_wanted=days_back + 3)
        totals = day_totals(blocks, now)
        first = now.date() - timedelta(days=days_back)
        rows = [{"day": d.isoformat(), "card": card, "tips": tips, "from": "yetipay"}
                for d, (card, tips) in sorted(totals.items()) if d >= first and card >= 0]
        print("Yetipay: " + describe(blocks, now))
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
