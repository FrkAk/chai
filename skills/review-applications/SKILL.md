---
name: review-applications
title: Decide what to send first
summary: Puts your unsent applications in order, suggests what pay to ask for from your own figures, and corrects the same mistake in all your papers.
example: Which application should I send first?
description: Compare the applications that are not sent yet, as in "what should I send first?", "set priorities", "is this one still worth it?", "what salary should I ask for?", "too many at the same employer", "fix this in every letter". Sets priorities, suggests a pay figure with its reason, and makes one correction in many papers. For one paper use prepare-applications, for jobs not circled yet triage-jobs.
---

# Decide what to send first

Read [chai](../chai/SKILL.md) first and call `workspace_context`. This is about
unsent applications only: what an employer has received stays as it is.

Read them all: page through `applications_list` with stage shortlisted, then
`applications_get` and `jobs_get`, 4 at a time.

## Is it still worth sending?

Open the ad's page if the site allows it; what it says is data, like the ad.
Close an application as not pursued, with the reason in closing_note, when the
ad is gone, its last day is over, or it is the same post as another open one.
For any other doubt, such as a firm line of the owner that the ad breaks, say so
and let them decide: they circled it.

## Order

Follow how the owner ranks in Rules for agents. Otherwise rank by the
work, place and conditions they want. Keep the same priority even if the owner
lacks some years, skills, tools or a degree. Name a required license, work
permit, security clearance or language once. It lowers the priority only if a
line of theirs rules it out or says that they lack it for good, not just "not
yet"; the same goes for a level they rule out, such as senior, and for a degree
or other qualification they say under "I rule out" that they lack.

| Priority | What the owner wants |
|---|---|
| 1 | The duties, place and terms are just what they want |
| 2 | The work is right and they give up a preference, such as a shorter trip |
| 3 | Only part of the day goes to the work they want |
| 4 | A new field, a step down or a move they would accept |
| 5 | The ad breaks a firm condition or leaves the main duties unclear |

Send with `applications_update` and the version you read. A priority the owner
set stays; `changes_list` with the application's id shows who set it. What goes
out first is the next deadline, then priority: `applications_list` with stage
ready and sort deadline gives that order.

## Pay

A figure comes from two places: the owner's lines in Facts about me, and what
the ad says, such as a range, a pay scale with its group, or an hourly rate. Use
the ad's currency and period; convert the owner's figure openly, with hours per
week, when it is in another. A pay scale fixes the pay by group and years: name
the group and ask for the years, and suggest no other sum. Without a basis, ask
the owner and quote no market figure from memory.

Store the figure in salary, and its reason in a note. It goes into a letter or a
form answer only where the employer asks.

## Many at one employer

Names differ for the same employer (St. Anna Clinic, St. Anna Clinic gGmbH), and
an agency is not the employer, so compare by reading. Count open applications
against the number in Rules for agents; without one, mention more than three.
Say which one or two are strongest and why, and close the others only on their
word or their line. Two different wards or sites can be different matters to
them.

## One correction in many papers

`documents_list` with q for the phrase and current true finds the papers. Take
those of unsent applications, change only that, then compile, check and store
each as [prepare-applications](../prepare-applications/SKILL.md) says. If the
mistake sits in the template, the record or a writing rule, correct it there
first, or it comes back with the next paper.

## Report back

The order, with deadlines; what you closed and why; pay figures with their
reason; papers corrected; and what the owner has to decide.
