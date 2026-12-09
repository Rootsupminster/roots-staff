"""Roots: copy delivery sales from Deliverect into the Money page's Deliveries column.

Signs in to Deliverect (frontend.deliverect.com), opens Analytics > Orders, switches
the weekly day-by-hour table to Revenue and, one channel at a time, adds up each day's
column for this week and last week. Yesterday's and today's totals per channel are sent
to the Money page, which takes each platform's commission off (rates in its Settings).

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


# Runs inside the page: set up helpers for Deliverect's dropdowns (react-select).
DX_JS = r"""() => {
  const dx = window.__dx = {
    sleep: ms => new Promise(r => setTimeout(r, ms)),
    press(el) { ['mousedown', 'mouseup', 'click'].forEach(t => el.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, button: 0 }))); },
    controls() { return [...document.querySelectorAll('.list-select-filter-item__control')]; },
    viewCtl() { const wk = document.querySelector('.week-selector__date');
      const before = dx.controls().filter(c => c.compareDocumentPosition(wk) & Node.DOCUMENT_POSITION_FOLLOWING);
      return before[before.length - 1]; },
    chCtl() { // the "Filter on channels" box; remembered, as its label changes once a channel is picked
      if (!dx._ch || !dx._ch.isConnected) dx._ch = dx.controls().find(c => /filter on channels/i.test(c.textContent));
      return dx._ch; },
    async options(ctl) { dx.press(ctl); await dx.sleep(500);
      const names = [...document.querySelectorAll('.list-select-filter-item__option')].map(o => o.textContent.trim());
      document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); await dx.sleep(200); return names; },
    async pick(get, text) {
      let o = null, ctl = null;
      for (let t = 0; t < 6 && !o; t++) { // the list can be slow to fill on a fresh login
        ctl = typeof get === 'function' ? get() : get;
        if (!ctl || !ctl.isConnected) { await dx.sleep(1000); continue; }
        dx.press(ctl);
        for (let i = 0; i < 12 && !o; i++) { await dx.sleep(250);
          o = [...document.querySelectorAll('.list-select-filter-item__option')].find(o => o.textContent.trim() === text); }
        if (!o) { document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); await dx.sleep(1000); }
      }
      if (!o) return false; dx.press(o); await dx.sleep(300);
      document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); await dx.sleep(200); return true; },
    read: """ + READ_WEEK_JS + r""",
    async settle() { let last = null;
      for (let i = 0; i < 60; i++) { await dx.sleep(250); const r = dx.read(); const k = JSON.stringify(r);
        if ((r.empty || r.cells >= 168) && k === last) return r; last = k; }
      return dx.read(); },
  };
  return true;
}"""

# Runs inside the page: for each channel on its own, read this week and last week.
CHANNEL_WEEKS_JS = r"""async (weeks) => {
  const dx = window.__dx;
  if (!(await dx.pick(() => dx.viewCtl(), 'Revenue'))) throw new Error('Revenue view not found (view box: ' + ((dx.viewCtl() || {}).textContent || 'missing') + ')');
  const channels = (await dx.options(dx.chCtl())).filter(n => n && !/^no options$/i.test(n));
  const out = {}; let current = null;
  for (const ch of channels) {
    if (current) await dx.pick(dx.chCtl(), current);   // untick the last one
    await dx.pick(dx.chCtl(), ch); current = ch;
    const ws = [];
    for (let w = 0; w < weeks; w++) {
      ws.push(await dx.settle());
      if (w < weeks - 1) { document.querySelector('.week-selector__prev-week').click(); await dx.sleep(500); }
    }
    for (let w = 1; w < weeks; w++) { document.querySelector('.week-selector__next-week').click(); await dx.sleep(300); }
    out[ch] = ws;
  }
  return out;
}"""


def parse_week(week: dict) -> dict[date, float]:
    """{'range': '11/30/2026 - 12/06/2026', 'heads': ['Mon (Nov 30)', ...], 'sums': [...]}"""
    m = re.fullmatch(r"(\d\d)/(\d\d)/(\d{4}) - (\d\d)/(\d\d)/(\d{4})", week.get("range", ""))
    if not m:
        raise ImportError_("Couldn't read the week shown in Deliverect")
    monday = date(int(m[3]), int(m[1]), int(m[2]))
    if week.get("cells", 0) and len(week.get("heads", [])) != 7:
        raise ImportError_("Deliverect's daily table didn't show 7 days")
    if week.get("cells", 0) == 0:  # no orders that week (Deliverect shows no table)
        return {monday + timedelta(days=i): 0.0 for i in range(7)}
    if week.get("cells", 0) < 7 * 24:
        raise ImportError_("Deliverect's daily table didn't finish loading")
    return {monday + timedelta(days=i): round(v, 2) for i, v in enumerate(week["sums"])}


def read_weeks(email: str, password: str, weeks: int = 2) -> dict[str, list[dict]]:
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

            # Straight after sign-in Deliverect may bounce to its own landing page
            # (/orders/), sometimes after we've already asked for Analytics.
            # Let it settle, then go to Analytics > Orders, retrying a few times.
            date_box = page.locator(".week-selector__date")
            opened = False
            for attempt in range(4):
                try:
                    page.wait_for_load_state("networkidle", timeout=15_000)
                except Exception:
                    pass
                page.wait_for_timeout(2000)
                if "/dashboard/orders" not in page.url:
                    page.goto(ORDERS_URL, wait_until="domcontentloaded")
                try:
                    date_box.wait_for(timeout=20_000)
                    opened = True
                    break
                except Exception:
                    continue
            if not opened:
                raise ImportError_(f"Deliverect's Orders analytics didn't open ({where(page)})")
            date_box.scroll_into_view_if_needed()

            page.wait_for_timeout(1500)
            page.evaluate(DX_JS)
            out = page.evaluate(CHANNEL_WEEKS_JS, weeks)
            if not out:
                raise ImportError_("Couldn't find Deliverect's channel list")
        finally:
            browser.close()
    return out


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
        today = (date.fromisoformat(os.environ["REPORT_DATE"]) if os.environ.get("REPORT_DATE")
                 else datetime.now(LONDON).date())  # REPORT_DATE back-fills (within the last ~2 weeks)
        by_channel = read_weeks(os.environ["DELIVERECT_EMAIL"].strip(), os.environ["DELIVERECT_PASSWORD"])
        wanted = [today - timedelta(days=1), today]
        per_day: dict[date, dict[str, float]] = {d: {} for d in wanted}
        for ch, weeks in by_channel.items():
            days: dict[date, float] = {}
            for w in weeks:
                days.update(parse_week(w))
            for d in wanted:
                if d not in days:
                    raise ImportError_(f"Deliverect's table didn't include {d:%a %d %b}")
                if days[d]:
                    per_day[d][ch] = days[d]
        rows = [{"day": d.isoformat(), "delivery": round(sum(per_day[d].values()), 2), "channels": per_day[d],
                 "from": "deliverect"} for d in wanted]
        print("Deliverect: read " + ", ".join(f"{d:%a %d %b}" for d in wanted) + f" for {len(by_channel)} channel(s)")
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
