---
paths:
  - "backend/tests/**"
  - "frontend/tests/**"
  - "frontend/playwright.config.ts"
---

# Tests

Test a rule once, where it is enforced, which is usually the service. Then walk the whole way a
person or an agent goes. A test name is a sentence about what chai does. A fault gets a test
that fails without the repair.

## Backend

- `uv run pytest backend/tests/street` runs one folder, `uv run pytest -n auto` all of it. A test
  is in the folder of the code it covers.
- Take workspaces, clients, tokens and the clock from `backend/tests/conftest.py`, and data from
  the `*_fixtures.py` files. Each test gets its own copy of the database.
- Replace the transport to a job site (`patch_discovery`), and use a fake harness for Claude Code,
  Codex or Antigravity. No test needs the network, an account or a model.
- `-m performance` checks time limits on a large workspace. `-m renderer` prints CVs with
  Chrome or Chromium. Install one on your system, since the renderer tests do not find the
  browser Chai downloads.
- `backend/tests/corpus/` holds invented people, CVs and ads with the expected result. The
  READMEs in its folders explain the format.

## Dashboard

- `npm --prefix frontend test` runs the tests of plain functions (`tests/*.test.mjs`).
- The browser tests (`tests/*.spec.ts`) use the built dashboard, so build first:

```bash
npm --prefix frontend run build
npx --prefix frontend playwright install chromium
npm --prefix frontend run test:e2e -- tests/desk.spec.ts
```

- Import `test` and `expect` from `tests/fixtures.ts`. Each worker gets a server with invented data,
  reset before every test. An uncaught error of the page fails the test.
- Find things as a person does, by role and name. Wait for a state. A fixed
  wait is only for something that is itself a time, such as how long an ad was looked at.
- `go` in `tests/session.ts` opens a page, and `settled` waits until it is finished. Playwright's
  `networkidle` is slower and can say so too early.
- CI runs the browser tests in twelve parts with two workers each. It retries a failed test
  once to diagnose it and fails the run even if the retry passes. Fix the test or the code
  that made it fail.
- `@playwright/test` and the Playwright image in `.github/workflows/ci.yml` have the same version.
  Change both together.
- To look at what you changed, run `npm --prefix frontend run screenshots`. A picture of each page,
  in both looks and both sizes, is then in `frontend/screenshots/`. With `-- --docs` it makes the
  pictures of the README instead; that needs ffmpeg.

## Limits

Some tests hold a limit: size of the tool list, time of a query, size of a page. If a change goes
over one, make the change smaller. Raising a limit is a decision of its own, with its reason
in the pull request.
