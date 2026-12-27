---
name: setup-chai
title: Set up your job search
summary: Fills your profile from your old CV, asks what you look for and rule out, prepares the look of your papers and adds the first searches.
example: Set up chai with me from my CV.
description: Set up chai for a person who starts with it, or finish a setup that stopped halfway, as in "set up chai from my CV", "get me started", "finish setting up chai". Fills the career record, asks for wishes, limits and permissions, prepares templates, adds the first job sources and tries one application. For one later change use the skill of that part.
---

# Set up your workspace

Read [chai](../chai/SKILL.md) first. Call `workspace_context` with `include: ["background"]`
and do only what is missing, in this order. A few questions at a time, and none that the CV
or an earlier answer settles. Stop when asked.

1. **Tools.** Use `chai-files` in the operator workspace. Else use `curl` for files and
   `tectonic` or `pdflatex` for TeX. Install nothing without a yes. If a `curl` line
   cannot reach chai, its server needs CHAI_PUBLIC_URL set to an address you can reach.
2. **Career.** Offer **Profile › Bring in an old CV**: chai takes contact details out before a
   model reads it. If they give you the file, follow
   [maintain-career](../maintain-career/SKILL.md).
3. **What they want.** The work and what else they would take, places, hours, contract, lowest
   pay, and what they never want to see again. Ask whether each line is firm or a wish, since
   a firm one hides jobs. What employers will ask, such as permit, notice and languages,
   belongs in Facts about me. Save each line in their words with `preferences_update`, titles
   as `Roles: Gardener, florist` and places as `Where: Kassel`, to help chai choose what to
   check first and where to look.
   If the background has no "Lives in:" line, ask for the country and save it with
   `settings_update`, with the languages they speak.
4. **What you may do without asking**, such as circling what fits, putting aside what they rule
   out, or recording answers from their mailbox. Take only a clear yes; each line counts once
   they accept it in Settings.
5. **Their papers.** Save their own TeX with `templates_save` and its files with
   `files_upload`, or let them start with the example under How my papers look. Compile it with
   their real record and look at the PDF before you save.
6. **Where jobs come from**, as [manage-sources](../manage-sources/SKILL.md) says: the
   reviewed sources and employers they name first. Only the owner turns collection on.
7. **One trial.** When jobs are in, show the best three as
   [triage-jobs](../triage-jobs/SKILL.md) says, and prepare the one they pick with
   [prepare-applications](../prepare-applications/SKILL.md). What they change in it belongs in
   the Writing rules. Then offer a schedule: [run-job-search](../run-job-search/SKILL.md).

## Report back

What is set up, what is missing, what only they can do, and what to ask you next, such as
"go through my new jobs".
