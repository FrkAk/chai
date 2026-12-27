---
name: maintain-career
title: Keep your profile and rules current
summary: Takes a CV, a certificate or what you say into your career record, asks for what is missing, and learns how you write.
example: I finished my first aid course in May, add it to my CV.
description: Keep the owner's career record, templates and written rules true and current, as in "update my profile from this CV", "add my new job", "I passed my exam", "make my profile stronger", "learn how I write", "change the look of my CV", "what do you keep getting wrong?". Compares new material with the record and asks about what does not fit together. For the CV or letter of one job use prepare-applications.
---

# Keep your profile and rules current

Read [chai](../chai/SKILL.md) first. Profile holds the whole career in far more detail than any
CV: jobs are judged from it and every CV is written from it. So keep every detail in the
owner's own plain words, and polish nothing.

## Take in new material

Call `workspace_context` with `include: ["career_full"]` and read the whole file. Compare it entry
by entry: add what is new, work in more detail, ask which is right when dates, titles or scope
differ, and keep what the new CV leaves out. You cannot see hidden entries, so ask before adding
what may be one.

Give each thing they did its own fact, understandable alone: what, for whom, how, with what,
what came of it with the numbers, their part and the team's. Certificates, licenses and training
are courses; permit, notice and pay belong in Facts about me.

Show what you will add and change, and after a yes save it with `career_save`, `highlights_save`
and `profile_update`. It counts once they confirm it in Profile. A confirmed entry and contact
details they change there themselves.

## Ask for what is missing

`workspace_context` with `include: ["questions"]` has the open questions. Ask one at a time, in
the order given. Never offer an answer: people nod at what is
offered. Save the answer with the question's ids, also "no" and "I don't know", so that nobody
asks again.

## How they write

Offer once to learn it from two or three texts of theirs; their AI provider sees them. Propose a
few Writing rules from what the texts really show, odd habits too, and take no facts from them.

When asked, or once a week in a run, look at `workspace_context` with feedback_since and
`changes_list` with actor owner, and propose a line for what they corrected more than once.

## Templates

`templates_get` and `files_download` give the TeX and its files. Change what was asked, compile
with real entries, look at the PDF, and save with `templates_save`. Page limits belong there.

## Report back

What you added and changed, by title; what waits for their yes in Profile; open questions; and
unsent applications whose papers would gain from it.
