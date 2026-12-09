"""
Just Eat payouts -> the Money page's Just Eat commission rate.

Signs in to Just Eat Partner Hub (with an authenticator code made from the
JUSTEAT_TOTP_SECRET setup key, if the login asks for one), opens the latest weekly
invoices and reads, for each week, what Just Eat pays out plus any cash orders
(the driver keeps that cash, so it has already reached you). The Money page
compares that with what customers paid on Just Eat (from Deliverect) and sets the
Just Eat commission % from the newest complete week.

Env:
  JUSTEAT_EMAIL, JUSTEAT_PASSWORD, JUSTEAT_TOTP_SECRET (optional)
  MONEY_IMPORT_KEY
  DRY_RUN=1   read only, save nothing
"""
import base64
import hashlib
import hmac
import os
import re
import struct
import sys
import time
from datetime import datetime

import requests

from import_takings import SUPABASE_PUBLIC_KEY, SUPABASE_URL, ImportError_, safe_reason

HUB = "https://partner-hub.just-eat.co.uk"
LIST_URL = f"{HUB}/orders-and-invoices/invoices"

# All visible text, including text inside shadow roots (the invoice lives in one).
TEXT_JS = r"""() => {
  let out = document.body ? document.body.innerText : '';
  const walk = root => root.querySelectorAll('*').forEach(el => {
    if (el.shadowRoot) { out += ' ' + el.shadowRoot.textContent; walk(el.shadowRoot); } });
  walk(document);
  return out.replace(/\s+/g, ' ');
}"""


def totp(secret: str, at: float | None = None) -> str:
    key = base64.b32decode(re.sub(r"[\s-]", "", secret).upper() + "=" * (-len(re.sub(r"[\s-]", "", secret)) % 8))
    counter = int((at or time.time()) // 30)
    h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 15
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def money(s: str) -> float:
    return float(s.replace(",", ""))


def parse_invoice(text: str) -> dict | None:
    period = re.search(r"(\d{1,2} \w{3,4} \d{4}) - (\d{1,2} \w{3,4} \d{4})", text)
    paid = re.search(r"receive from Just Eat\s*(-?)\s*£\s*([\d,]+\.\d{2})", text)
    if not period or not paid:
        return None
    def d(s):
        a, m, y = s.split()
        return datetime.strptime(f"{a} {m[:3]} {y}", "%d %b %Y").date()
    s, e = d(period.group(1)), d(period.group(2))
    if (e - s).days != 6:
        return None
    cash = sum(money(x) for x in re.findall(r"cash orders? totalling\s*£\s*([\d,]+\.\d{2})", text)[:1])
    total = money(paid.group(2)) * (-1 if paid.group(1) else 1) + cash
    return {"start": s.isoformat(), "end": e.isoformat(), "total": round(max(total, 0.0), 2)}


def sign_in(page, email: str, password: str, secret: str) -> None:
    page.goto(LIST_URL, wait_until="domcontentloaded")
    email_box = page.locator("input[type=email], input[name=email], input[name=username], input[autocomplete=username]").first
    try:
        email_box.wait_for(timeout=30_000)
    except Exception:
        if "/orders-and-invoices" in page.url:
            return
        raise ImportError_(f"Just Eat's sign-in page didn't appear ({where(page)})") from None
    for name in ("Reject all", "Reject All", "Necessary only", "Accept all", "Accept All"):
        b = page.get_by_role("button", name=name)
        if b.count():
            try:
                b.first.click(timeout=3000)
            except Exception:
                pass
            break
    email_box.fill(email)
    pw = page.locator("input[type=password]").first
    if not pw.is_visible():
        page.get_by_role("button", name=re.compile(r"^(continue|next)$", re.I)).first.click()
        pw.wait_for(timeout=30_000)
    pw.fill(password)
    submit = page.locator("#kc-login, button[type=submit], input[type=submit]").first
    if submit.count():
        submit.click()
    else:
        pw.press("Enter")

    # Either we land in Partner Hub, or it asks for an authenticator code.
    code_box = page.locator("input[name=otp], #otp, input[name=totp], input[autocomplete=one-time-code], "
                            "input[name*=code i], input[inputmode=numeric]").first
    deadline = time.time() + 60
    while time.time() < deadline:
        if page.url.startswith(HUB) and "login" not in page.url:
            return
        if code_box.count() and code_box.is_visible():
            if not secret:
                raise ImportError_("Just Eat asked for an authenticator code: add the JUSTEAT_TOTP_SECRET secret")
            # avoid a code that is about to expire
            if time.time() % 30 > 25:
                page.wait_for_timeout(6000)
            code_box.fill(totp(secret))
            page.get_by_role("button", name=re.compile(r"^(verify|continue|submit|log ?in|sign ?in)$", re.I)).first.click()
            try:
                page.wait_for_url(lambda u: u.startswith(HUB) and "login" not in u, timeout=45_000)
                return
            except Exception:
                raise ImportError_(f"Just Eat didn't accept the authenticator code ({where(page)})") from None
        page.wait_for_timeout(1000)
    raise ImportError_("Just Eat sign-in failed: check the JUSTEAT_EMAIL and JUSTEAT_PASSWORD secrets"
                       f" ({where(page)}{page_message(page)})")


def read_invoices(email: str, password: str, secret: str, weeks: int = 4) -> list[dict]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get("PW_CHANNEL") or None)
        context = browser.new_context(locale="en-GB", timezone_id="Europe/London", viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.set_default_timeout(45_000)
        try:
            sign_in(page, email, password, secret)
            if "/orders-and-invoices/invoices" not in page.url:
                page.goto(LIST_URL, wait_until="domcontentloaded")
            links = page.locator("a[href*='/orders-and-invoices/invoices/']")
            try:
                links.first.wait_for(timeout=60_000)
            except Exception:
                raise ImportError_(f"Just Eat's invoice list didn't load ({where(page)})") from None
            hrefs = [h for h in links.evaluate_all("els => els.map(e => e.getAttribute('href'))") if re.search(r"/invoices/\d+$", h or "")]
            out = []
            for h in hrefs[-weeks:][::-1]:
                page.goto(HUB + h if h.startswith("/") else h, wait_until="domcontentloaded")
                row = None
                for _ in range(20):
                    page.wait_for_timeout(1000)
                    row = parse_invoice(page.evaluate(TEXT_JS))
                    if row:
                        break
                if row:
                    out.append(row)
        finally:
            browser.close()
    if not out:
        raise ImportError_("Couldn't read any weeks from Just Eat's invoices")
    return out


def page_message(page) -> str:
    """Any error message or field labels on the page, without logins or numbers, to help fix sign-in."""
    try:
        bits = page.locator(".alert, [role=alert], .kc-feedback-text, #input-error, [id*=error], [class*=error], label, button").all_inner_texts()[:10]
        txt = " / ".join(b.strip()[:60] for b in bits if b.strip())
        return f"; page says: {safe_reason(Exception(txt))}" if txt else ""
    except Exception:
        return ""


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
                         json={"p_key": key, "p_platform": "Just Eat", "p_weeks": weeks}, timeout=30)
    if resp.status_code == 403 or "not allowed" in resp.text:
        raise ImportError_("The Money page refused the import key: check the MONEY_IMPORT_KEY secret")
    if resp.status_code >= 300:
        raise ImportError_(f"Saving Just Eat payouts failed (HTTP {resp.status_code})")
    return resp.json()


def main() -> int:
    try:
        if not os.environ.get("JUSTEAT_EMAIL"):
            print("Just Eat: not set up yet (no JUSTEAT_EMAIL secret). Skipped.")
            return 0
        weeks = read_invoices(os.environ["JUSTEAT_EMAIL"].strip(), os.environ["JUSTEAT_PASSWORD"],
                              os.environ.get("JUSTEAT_TOTP_SECRET", "").strip())
        print(f"Just Eat: read {len(weeks)} weekly invoice(s), newest week from {weeks[0]['start']}")
        if os.environ.get("DRY_RUN") == "1":
            print("Just Eat dry run: nothing saved.")
            return 0
        out = save(os.environ["MONEY_IMPORT_KEY"].strip(), weeks)
        r = out.get("rate")
        print(f"Just Eat: commission set to {r['rate']}% from the week of {r['start']}" if r
              else "Just Eat: payouts saved; no complete week to set the rate from yet")
        return 0
    except KeyError as exc:
        print(f"Just Eat: missing secret {exc.args[0]}")
    except ImportError_ as exc:
        print(f"Just Eat failed: {exc}")
    except Exception as exc:
        print(f"Just Eat failed: unexpected {type(exc).__name__}: {safe_reason(exc)}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
