---
name: track-applications
title: Keep track of your applications
summary: Records answers, interview times and offers you mention, says what waits for you and what to send first.
example: The robotics company called, my interview is on Monday at 10.
description: Say what is due, put unsent applications in order, and record what happened to sent ones. Use it for "what do I have to do this week?", "what's waiting?", "what should I send first?", "is this one still worth it?", "too many at the same employer", "they invited me", "I got a rejection from X", "I applied to Y yesterday", "I have an offer until Friday", "should I ask again?", "close the ones that never answered", "I took the job". Takes the news from the owner, or from a mailbox they named, and drafts the follow-up that they send. To do the work that is due use run-job-search, to get ready for the talk prepare-interview.
---

# Keep track of your applications

Read [chai](../chai/SKILL.md) first and call `workspace_context`.

## Record what happened

Find the application by employer or title. Employers also answer under other names, such as an
agency; if none clearly matches, show the likely ones and ask.

Send the answer as reply with `applications_update`: its kind, its day, a short note in the
owner's words. The stage follows unless the kind is other. A further round is a new interview reply,
a new time for the same one is reply_fix. An answer needs an application stamped Applied, which only
the owner does, so ask for that first. Record from a mailbox only if a line of theirs names it,
and only the employer's answer to this job.

Close with stage closed, expected_version, the reason in closing_note and the outcome. Use
not_pursued if the owner stops, no_response if they or a line of theirs say so, accepted if
they took the job. Then ask about the other open ones and whether to stop collecting.

## What waits

From `applications_list`, each with its day, the most urgent first: offers to answer and
interviews; ready to send and deadlines soon; what only the owner can supply; quiet ones to ask
again or close. New jobs last, as a number.

For a quiet one, draft three or four sentences: which job and when they applied, one fact that
helps the reader, one question. Save it as a note.

## What to send first

The next deadline, then priority: 1 is just what they want in work, place and terms, 5 breaks a
firm line of theirs. Rank by what they want, not by what they lack, and leave a priority they set.
Close what is gone or over, and ask about any other doubt, since they circled it. For several at
one employer, say which one or two are strongest.

## How is it going?

`stats_get` counts. Give "3 of 14 answered", no percentages, and below about ten sent say that
it is too early to conclude anything.

## Report back

What you recorded and where each stands now; what the owner has to do next, with its day; the
order to send; what you would close, as one question.
