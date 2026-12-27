---
name: run-job-search
title: Do the whole round
summary: Goes through new jobs, prepares papers, looks at deadlines and answers, and tells you what is left for you, once or every day.
example: Do my job search for today.
description: Do all the work that is due in one go, from new jobs to finished papers and follow-ups. Use it for "run my job search", "do the daily run", "get everything ready", also to set up a run on a schedule ("do this every morning") and for the report of a week ("what happened this week?"). To only hear what is due use track-applications; for one step use the skill of that step.
---

# Do the whole round

Read [chai](../chai/SKILL.md) first and call `workspace_context`. Rules for agents may leave out steps or
limit them.

1. What cannot wait, as [track-applications](../track-applications/SKILL.md) says. First, so that the
   report has it whatever happens later.
2. New jobs: [triage-jobs](../triage-jobs/SKILL.md).
3. Papers for circled jobs without them: [prepare-applications](../prepare-applications/SKILL.md). If
   you cannot finish one, note why on the application and take the next. If your allowance runs
   short, stop after a finished paper.
4. Follow-ups for quiet applications, and what to send first.

## Report back

At most ten lines: what is due and when; what is ready to send, the next deadline first; your
questions; what you did, in numbers; what failed. When nothing happened, one sentence.

For a week: new jobs and how many were worth a look, sent, answers, sources that brought nothing or
fail, what agents changed, and the one thing you would change next week, with the reason.

## On a schedule

A round needs the owner's computer: a service in the cloud cannot reach a chai that runs only there.
Use its scheduler or their harness's local tasks. examples/operator-workspace has files for
cron, launchd and systemd with Claude Code. With the owner:

- a key for this schedule alone, from Settings, Connections, kept in the scheduler's environment. It
  ends after 30 days, and then the runs stop without a word: tell them the day.
- permission for chai's tools and the folder's command `chai-files` only. Never allow `curl` or a TeX
  engine with a wildcard: with nobody watching, a hostile ad could use them to send files away.
- what the run may do, as lines in Rules for agents.

It works when the first run, with the owner watching, has left its report.
