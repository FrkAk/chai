# Collectors

A collector reads jobs from one kind of site and hands them over as postings. Read
this before you change one or add another.

- **Reviewed boards:** Set `local_board` in `directory.json` only after checking that the
  employer hires in the listed cities and jobs elsewhere are rare exceptions.
- **Requests:** Send every request through `fetch_bytes` or the `ProviderBudget` you
  are given, previews, redirects and detail pages included. They space the requests,
  keep a server's cooldowns and connect only to public addresses that were checked. A
  new kind of HTTP client needs the same address check first ([pinning.py](pinning.py)).
- **Progress:** The LinkedIn, Indeed and Glassdoor readers and company boards except Lever
  and Ashby ([company.py](company.py)) save pages and open details with
  `source["on_checkpoint"](state)`. The next run finds them in `source["checkpoint"]`. A
  run can stop after any request, so a resumed one must not lose or repeat finished work.
  Set `complete` only when nothing is left to read.
- **Jobs:** The same readers hand over each job with `source["on_item"](item)`. A job
  without its full text stays in the checkpoint until the text is there. One failed
  request does not discard the jobs already read. Lever, Ashby, feeds, Arbeitnow and
  "Who is hiring" on Hacker News return all jobs at the end, so a failed request there
  means reading again from the start.
- **Details:** When the site lists jobs with their full text, read that list. Otherwise
  read each job's page, and use the text chai already has while it is recent. A company
  board gets up to `max_results` ad pages per turn. Scheduled checks take another turn for
  unread ads. When the next visit is due, refresh the list and keep finished work.
  Read unread ads first, giving priority to ads waiting six days,
  then chosen places and ads about to pass 14 days. Revisit the oldest reads first, each
  at most once in 24 hours. One whose page failed is due again at once,
  behind the others that are due. chai remembers when it opened a job that it did not
  keep. `postponed_descriptions` counts the jobs that still wait for their first look.
  Stop when the site asks for a login or a captcha.
- **Company job boards:** [catalog.py](catalog.py) names each one and how it gives its
  texts. One marked `metadata` gives no full text, so it works in the preview only.
  Recruitee, d.vinci and SuccessFactors boards on a company's own domain use that host with a
  slash at the end. Requests count for the board and for `manual`. An agent cannot name
  one: it saves the careers page, which waits for the owner (`address_kind` in
  [policy.py](policy.py)).
- **d.vinci:** Check robots.txt at the root before reading `jobPublication/list.json`
  on the default board or under `/portal/<name>/`. The full list includes the text.
  Group translations by opening number and use the matching publication's title, link
  and text. A broken list cannot establish that jobs disappeared.
- **SuccessFactors:** After checking robots.txt, read `/googlefeed.xml` in chunks.
  The 64 MiB limit applies both before and after decompression. Count places across
  the feed and apply the limit after grouping translations and places by job number.
  A check reads selected descriptions from a temporary file. The preview keeps the
  parsed list in memory for changes to the filters. In both cases the descriptions
  together must fit in 64 MiB after conversion to UTF-8. The feed's expiration date
  says nothing about when applications close.
