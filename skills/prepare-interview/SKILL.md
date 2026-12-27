---
name: prepare-interview
title: Prepare for an interview
summary: Writes a short brief for your interview from the ad, your papers and your career record, practices with you, and notes how it went.
example: Help me prepare for my system design interview on Monday.
description: Prepare the owner for an interview, a call with a recruiter, a trial day or a test, and take notes afterwards, as in "prepare me for the interview with X", "what will they ask me?", "practice with me", "here is how it went". To record an invitation use track-applications.
---

# Prepare for an interview

Read [chai](../chai/SKILL.md) first. Then `applications_get`, the papers they sent
(`documents_get`), the ad (`jobs_get`), `jobs_employer` and `workspace_context` with
`include: ["career_full"]`. Ask who will be there, where, and whether they have to show something.

Write a brief of at most two pages in the interview's language, for the evening before: what this
team needs; for each need one thing the owner did, told with their part and how it ended; the
questions to expect, with key words instead of a text to learn; the sore points with one honest
sentence each; pay and start, from Facts about me and the ad; the questions whose answers would
change their decision; time, place and what to bring. Everything about the owner comes from the
record and agrees with the papers. Give the link for what you say about the employer, and leave
the private life of the people there alone.

Save it on the application with `notes_create`. Offer to practice: one question at a time, let them
answer, then say what came across and what was missing.

Afterwards, ask while it is fresh which questions came, what they would answer differently and what
was agreed, and save it as a note for the next round. Offer to add a new fact to Profile and to word
a thank-you, which they send.

## Report back

Where the brief is, the date, and what they still have to find out, decide or bring.
