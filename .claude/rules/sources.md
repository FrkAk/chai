---
paths:
  - "backend/chai/jobs/collectors/**"
  - "backend/chai/jobs/discovery/**"
  - "backend/chai/jobs/fetching.py"
  - "backend/chai/_vendor/sites/**"
  - "backend/tests/jobs/**"
---

# Job sites and their limits

chai reads other people's servers from somebody's home address. Too many requests cost
them, and can get the person blocked.

## The gate

- Every request that chai makes to a job site goes through the shared gate,
  `DiscoveryService.fetch_bytes` or the `ProviderBudget` a collector is given: scheduled and
  manual checks, previews, imports of one address, redirects and detail pages. Never open
  another HTTP client.
- The gate stores the pause between requests and a site's own limits (429, `Retry-After`) in
  the database, so a restart does not reset them. It connects only to public addresses
  that it has checked, and checks each redirect again.
- The demo, a restored workspace and the owner's pause close the gate. A closed gate refuses
  before the name of the site is looked up.
- Chai opens no address that an agent names until the owner has looked at it. A new way to
  reach a site calls `require_known_address` (`test_program_limits.py` walks all operations).
- Start and updates turn on reviewed sources in the owner's places. What is unticked or
  paused stays off, and no agent may widen the choice (`test_confirm_sources.py`).
- An access check, a login or a CAPTCHA ends the affected work, and the person is told. Do not
  go around it.

Checked by `test_architecture.py`, `test_collectors.py`, `test_provider_pinning.py`,
`test_fetching.py` and `test_closed_gate.py`.

## Terms of the sites

For the reviewed list, take a board name only from a link on the employer's own page.

Read the terms of a site before you add it. `TERMS` in `collectors/policy.py` holds the
sites that forbid automated reading or may forbid it, and those with conditions. The gate
refuses a site marked `blocked`. The dashboard tells the person about a `risk`. Only the owner
can turn on Arbeitsagentur for a search. An agent can then run that search.
The preview of a careers site also follows its
`robots.txt` (`test_sitemap_robots.py`).

## Collecting

- Take an ad into the workspace only once its text is usable. Until then it stays in the
  checkpoint of the run and is counted nowhere. Otherwise a headline would take the
  place of the full ad that comes later (`test_complete_acquisition.py`).
- Save progress in the checkpoint, so that a stopped run goes on where it was
  (`test_collection_resume.py`). Keep what was read when a later request fails.
- What a person typed in by hand is kept, also when it is incomplete.
- Keep what the source says apart from what chai derives. If the ad does not say it, it is
  unknown (`test_evidence_*.py`).
- Two ads become one job only through the same address or the site's own number, or when the
  owner merges them. Likeness is only shown.

Tests use invented answers of the sites and a replaced transport. No test contacts a site.
`backend/chai/jobs/collectors/README.md` has the details for writing a collector.
