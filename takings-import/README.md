# Takings import (GoEpos + Yetipay + Deliverect)

Copies each day's card and cash takings from GoEpos Web Office into the Roots Money page
(`/money/` and Jodie's `/money-view/`). It runs on GitHub's servers through the day
(see `.github/workflows/takings-import.yml`), reading yesterday and today each time.

- Signs in with a **reports-only** Web Office login, kept in GitHub secrets.
- Each morning `yetipay_cards.py` reads Yetipay Basecamp's End of day reports (Roots site)
  and uses total minus card tips as the card figure (tips are the staff's). The tips are shown
  separately on the Money page. The till's card figure is kept too, and the Money page
  flags any day where they differ by £1 or more. It never runs a manual report.
- Days typed in by hand on the Money page are never overwritten. To hand a day back to
  the till, clear both boxes for that day.
- If card + cash don't add up to GoEpos net sales, nothing is saved and the run fails,
  so a changed report layout can't put wrong numbers on the page.
- This repository is public: the log only says whether a run worked, never figures.

## Secrets (Settings → Secrets and variables → Actions)

| Secret | What |
|---|---|
| `GOEPOS_EMAIL` | the reports-only Web Office login |
| `GOEPOS_PASSWORD` | its password |
| `MONEY_IMPORT_KEY` | the key that lets this fill in takings (and nothing else) |
| `YETIPAY_EMAIL` | a non-admin Basecamp login with access to the Roots site |
| `YETIPAY_PASSWORD` | its password |
| `DELIVERECT_EMAIL` | a Deliverect login that can see Analytics |
| `DELIVERECT_PASSWORD` | its password |

Each part can be set up on its own; a missing login is skipped.

`deliverect_sales.py` reads Analytics > Orders > the weekly table in Revenue view, one channel at a
time (what customers paid on Deliveroo, Uber Eats, Just Eat and storekit), and saves yesterday's
and today's totals per channel. The Money page takes each platform's commission off (rates in its
Settings) so the Deliveries column shows what actually arrives.

## Test it

Actions → **Takings import** → **Run workflow**, with "dry run" ticked. A green run
means GoEpos was read and the figures add up. Run again unticked to save.

## Tests

`pip install -r requirements.txt && python -m playwright install chromium && pytest -q tests`

On GitHub the scripts use the runner's own Google Chrome (`PW_CHANNEL=chrome`), so no browser is downloaded.
