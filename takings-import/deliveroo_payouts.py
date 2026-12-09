"""
Deliveroo payouts -> the Money page's Deliveroo commission rate.

Signs in to Deliveroo Partner Hub, reads the Invoices list (one row per week:
the period covered and the total Deliveroo pays out), and sends the recent weeks
to the Money page. The Money page compares the newest complete week with what
customers paid on Deliveroo that week (from Deliverect) and sets Deliveroo's
commission % from it, so the Deliveries column shows what actually arrives.

Env:
  DELIVEROO_EMAIL, DELIVEROO_PASSWORD   a Partner Hub login that can see Invoices
  MONEY_IMPORT_KEY                      the Money page import key
  DRY_RUN=1                             read only, save nothing
"""
import os
import re
import sys
from datetime import datetime

import requests

from import_takings import SUPABASE_PUBLIC_KEY, SUPABASE_URL, ImportError_, safe_reason

HUB = "https://partner-hub.deliveroo.com"
INVOICES_URL = f"{HUB}/reports/invoices"
ROW = re.compile(
    r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*\s+(\d{1,2}\s+\w+\s+\d{4})\s*[–-]\s*"
    r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*\s+(\d{1,2}\s+\w+\s+\d{4})\s+"
    r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*\s+\d{1,2}\s+\w+\s+\d{4}\s+"
    r"(-?)£([\d,]+\.\d{2})")


def parse_date(s: str):
    d, m, y = s.split()
    return datetime.strptime(f"{d} {m[:3]} {y}", "%d %b %Y").date()


def parse_invoices(text: str) -> list[dict]:
    weeks, seen = [], set()
    for a, b, neg, amt in ROW.findall(text):
        s, e = parse_date(a), parse_date(b)
        if (e - s).days != 6 or s in seen:
            continue
        seen.add(s)
        total = float(amt.replace(",", "")) * (-1 if neg else 1)
        weeks.append({"start": s.isoformat(), "end": e.isoformat(), "total": max(total, 0.0)})
    weeks.sort(key=lambda w: w["start"], reverse=True)
    return weeks[:8]


def read_invoices(email: str, password: str) -> list[dict]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get("PW_CHANNEL") or None)
        context = browser.new_context(locale="en-GB", timezone_id="Europe/London", viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.set_default_timeout(45_000)
        try:
            page.goto(f"{HUB}/login", wait_until="domcontentloaded")
            try:
                page.locator("input[type=email], input[name=email]").first.wait_for(timeout=30_000)
            except Exception:
                raise ImportError_(f"Deliveroo's sign-in page didn't appear ({where(page)})") from None
            # cookie banner, if any
            for name in ("Reject all", "Reject All", "Accept all", "Accept All"):
                b = page.get_by_role("button", name=name)
                if b.count():
                    try:
                        b.first.click(timeout=3000)
                    except Exception:
                        pass
                    break
            page.locator("input[type=email], input[name=email]").first.fill(email)
            page.locator("input[type=password]").first.fill(password)
            page.get_by_role("button", name=re.compile(r"^log ?in$", re.I)).first.click()
            try:
                page.wait_for_url(lambda u: "/login" not in u, timeout=45_000)
            except Exception:
                if page.get_by_text(re.compile(r"code|verify|captcha|robot", re.I)).count():
                    raise ImportError_("Deliveroo asked for a code or a robot check, so it can't be read automatically") from None
                raise ImportError_("Deliveroo sign-in failed: check the DELIVEROO_EMAIL and DELIVEROO_PASSWORD secrets"
                                   f" ({where(page)})") from None
            page.wait_for_timeout(2000)
            page.goto(INVOICES_URL, wait_until="domcontentloaded")
            try:
                page.get_by_text(re.compile(r"res-[a-z]{2}-\d+")).first.wait_for(timeout=60_000)
            except Exception:
                raise ImportError_(f"Deliveroo's Invoices list didn't load ({where(page)})") from None
            page.wait_for_timeout(1500)
            text = page.locator("body").inner_text()
        finally:
            browser.close()
    weeks = parse_invoices(text)
    if not weeks:
        raise ImportError_("Couldn't read any weeks from Deliveroo's Invoices list")
    return weeks


def where(page) -> str:
    try:
        path = re.sub(r"^https://[^/]+", "", page.url.split("?")[0]) or "/"
        heads = [h.strip()[:40] for h in page.locator("h1, h2").all_inner_texts()[:3] if h.strip()]
        return f"page {path}" + (f", headings: {' / '.join(heads)}" if heads else "")
    except Exception:
        return "page unknown"


def save(key: str, weeks: list[dict]) -> dict:
    resp = requests.post(f"{SUPABASE_URL}/rest/v1/rpc/money_import_payouts",
                         headers={"apikey": SUPABASE_PUBLIC_KEY, "Content-Type": "application/json"},
                         json={"p_key": key, "p_platform": "Deliveroo", "p_weeks": weeks}, timeout=30)
    if resp.status_code == 403 or "not allowed" in resp.text:
        raise ImportError_("The Money page refused the import key: check the MONEY_IMPORT_KEY secret")
    if resp.status_code >= 300:
        raise ImportError_(f"Saving Deliveroo payouts failed (HTTP {resp.status_code})")
    return resp.json()


def main() -> int:
    try:
        if not os.environ.get("DELIVEROO_EMAIL"):
            print("Deliveroo: not set up yet (no DELIVEROO_EMAIL secret). Skipped.")
            return 0
        weeks = read_invoices(os.environ["DELIVEROO_EMAIL"].strip(), os.environ["DELIVEROO_PASSWORD"])
        print(f"Deliveroo: read {len(weeks)} weekly payout(s), newest week from {weeks[0]['start']}")
        if os.environ.get("DRY_RUN") == "1":
            print("Deliveroo dry run: nothing saved.")
            return 0
        out = save(os.environ["MONEY_IMPORT_KEY"].strip(), weeks)
        r = out.get("rate")
        print(f"Deliveroo: commission set to {r['rate']}% from the week of {r['start']}" if r
              else "Deliveroo: payouts saved; no complete week to set the rate from yet")
        return 0
    except KeyError as exc:
        print(f"Deliveroo: missing secret {exc.args[0]}")
    except ImportError_ as exc:
        print(f"Deliveroo failed: {exc}")
    except Exception as exc:
        print(f"Deliveroo failed: unexpected {type(exc).__name__}: {safe_reason(exc)}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
