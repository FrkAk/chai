---
name: manage-sources
title: Look in the right places for jobs
summary: Adds searches and employers to follow, tries each one first, takes in single ads you found, and finds out why too much or too little comes in.
example: Look for part-time backend jobs in Amsterdam.
description: Decide where chai looks for jobs, and add single ads by hand, as in "search for...", "follow this company", "add this job", "here is an ad I found", "why do I get so much rubbish?", "why is nothing coming in?", "which searches are worth it?". Tries every source before saving it and judges it by what the owner circled. To judge ads that are in already use triage-jobs.
---

# Look in the right places for jobs

Read [chai](../chai/SKILL.md) first and call `workspace_context`: their lines say what a useful job
is. `collection_get` with include kinds lists the kinds of source, their fields and the terms note
of each job site.

## A search

One title misses most jobs. Propose three to five, the broadest usual title first, then names of
the same or near work they may not know, and say why. One title and one place per source. Read them
the site's note before you add it.

Ask the owner to preview Arbeitsagentur. Try the others with `sources_run` and preview true,
and read the sample: too much that does not fit wants
a narrower word or exclude_titles, nearly nothing a broader one. Then `sources_save`. Keep
hours_old at least as long as the time between two checks, or ads are missed.

## An employer

Take the board from the link on the employer's own careers page: a guessed name can be somebody
else's. Leave a managed board alone, because your own source beside it stops the reviewed one. A
feed or careers page waits until the owner starts it. Save an employer you suggest yourself
paused.

## One ad

Look for its link first (`jobs_list`, url). Then `jobs_create` with the whole text unchanged, or
`jobs_update` if it is there without its text. chai does not open a link you send: ask for the text,
or have the owner press "Load the ad". Mark a cut-off text with metadata.description_complete false, or it
counts as whole.

## Too much, too little

Compare found with shortlisted in `sources_list`. For noise, read what was put aside
(`jobs_list` with source_id): one reason again and again belongs in the search. For too little,
`sources_get` shows the last checks and their errors. Leave a site that refused alone.
Only the owner can resume Arbeitsagentur after a block.

## Report back

What you added, changed or paused, with what the preview showed; what waits for the owner to turn
on; places chai cannot read; what failed and why.
