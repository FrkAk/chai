---
name: triage-jobs
title: Go through new jobs
summary: See which jobs fit and the words that decide it.
example: Go through my new jobs and show me what fits.
description: Judge new ads against what the owner wants and has done, with a verdict, a score and the words that decide. Use for "go through my new jobs", "anything good today?", "which of these suit me?", "why is this one hidden?", also to complete cut-off ads and find duplicates. For jobs they circled already use track-applications, for more or better ads manage-sources.
---

# Go through new jobs

Read [chai](../chai/SKILL.md) first. You judge, the owner decides.

1. Call `workspace_context` with `include: ["background"]`. You judge from I look for, I rule
   out, spoken_line and the background, and need its person_version later. If they wrote no
   wishes, ask first. `decisions` shows where they saw it differently: read their lines that way.
2. Take outdated verdicts first, since the owner reads these now, then jobs without a verdict of
   the last 14 days (`jobs_list`, include_counts). Older ones on request.
3. If an ad is cut off, get the whole text from the employer's own page and save it with
   `jobs_update`, or ask the owner to paste it.
4. Read [how to judge](references/how-to-judge.md) once, then each ad in full (`jobs_get`), and
   store the answers with `jobs_judge`. In `ad.written_in`, give a tag and quote for each language
   of the ad. In `ad.languages`, give each language a `tag`. Give alternatives the same `choice`
   number and each other language its own. After person_changed, read the context again and judge
   the rest anew.
5. Circle (`applications_create`) or put aside (`jobs_triage`, with a reason) only what the owner
   asks for now or a line of theirs covers.
6. `jobs_list` with signal likely_duplicate shows pairs. The same ad: the owner merges them.
   Another post: `jobs_link` with decision different. In doubt, ask.

## Report back

Counts per verdict; the best by title and company with a line each; what the maybes hang on,
as a few questions; the line of theirs that hid most jobs, in case it is too strict; what you
circled or put aside, and by which line; what is left, and why.
