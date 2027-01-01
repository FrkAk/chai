---
name: prepare-applications
title: Write a CV and letter for a job
summary: Reads the ad, writes the papers from your checked facts and puts them on your desk in chai. You read and send them.
example: Get the jobs I circled ready to send.
description: Write or change the CV, cover letter and form answers for a particular job and make the PDFs. Use it whenever somebody wants to apply for a job or needs a paper for one, as in "I want to apply at the clinic", "get my circled jobs ready", "redo the letter for X", "fix this in every letter", "what do I answer in their form?", "what salary should I ask for?". For the career record or the look of all CVs use maintain-career.
---

# Write a CV and letter for a job

Read [chai](../chai/SKILL.md) first. Finish one job at a time.

## Read

`applications_get` with its pinned note, `jobs_get` for the ad, `workspace_context` with
`include: ["career_full"]` for the record, `career_get` for more on an entry. A job without an
application starts with `applications_create`. Sent papers stay as they are, and so do papers of
the owner unless they ask.

Record what the employer wants with `applications_update`: deadline, required_documents, and
requirements in the ad's words. Make blocking only what is due now and missing, and always these
two, because only the owner can decide them:

- the ad wants no papers written with AI: write nothing until they or a line of theirs decide;
- it asks for a passport, bank or health details, a photo or a payment.

## Write

Follow [writing](references/writing.md), in the language the owner names; if they have not said,
ask. Write from confirmed entries only, in any language. An entry with visibility ask needs their
yes for this application, which the server does not check. If a need of the ad has nothing in the
record, ask once, all questions together, and save the answers as
[maintain-career](../maintain-career/SKILL.md) says.

A letter fills most of a page with what a CV cannot tell: the best reason to read on; two or
three things they did that this team needs, told as they were; the problem there they would take
on; why this employer, which only the owner knows, so ask; when they can start. It speaks as the
owner would aloud, and does not bring up what they lack.

A form answer begins with the answer and tells one piece of work well. Pay comes from Facts about
me and the ad, never from memory, and stands in a paper only if the ad asks.

## Make and store

`templates_get` and `files_download` give the owner's template and its limits. Compile it, look at
every page, and read its text with `pdftotext` as hiring software does. Would a colleague who was
there agree with every line? Without a TeX engine, leave the CV to the owner: "Let chai put it
together" on the Desk.

`documents_change_look` reprints a CV.
`documents_create` takes TeX and all cited career_ids and highlight_ids. Upload the PDF with its
`curl` or your folder's command. `documents_get` shows what a
machine reads, `applications_get` whether it is ready. A change is a new revision with
previous_id. The same fix in many papers: `documents_list` with q finds them; correct the
template, record or rule first if it began there.

## Report back

For each job: ready with its deadline, or what is missing; the facts you led with, what you left
out and why; your questions. Ask them to read the papers before sending.
