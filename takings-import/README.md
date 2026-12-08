# GoEpos takings import

Copies each day's card and cash takings from GoEpos Web Office into the Roots Money page
(`/money/` and Jodie's `/money-view/`). It runs on GitHub's servers through the day
(see `.github/workflows/takings-import.yml`), reading yesterday and today each time.

- Signs in with a **reports-only** Web Office login, kept in GitHub secrets.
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

## Test it

Actions → **GoEpos takings import** → **Run workflow**, with "dry run" ticked. A green run
means GoEpos was read and the figures add up. Run again unticked to save.

## Tests

`pip install -r requirements.txt && python -m playwright install chromium && pytest -q tests`
