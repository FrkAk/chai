---
paths:
  - "backend/chai/**/*.py"
  - "backend/tests/web/**"
---

# The server

## One operation, two ways in

Business rules live in the services. The dashboard, scripts and agents reach them
through the same function, so no way in can do what another one refuses.

- To add an operation, write a function in `web/interfaces/` with typed arguments and mark it
  `@operation`. chai makes the REST route, its schema and the MCP tool from it, all with the
  function's name and docstring. Names are like `jobs_update`: what, then the verb.
  `web/interfaces/preferences.py` is a short example.
- Whatever the dashboard does is a REST operation. Every read and write is also an MCP
  tool, or names the tool that does the work (`mcp="jobs_triage"`). REST only are
  `OWNER` and `DESTRUCTIVE` operations, and the routes for chai's own programs
  (`mcp=False`).
- Routes for bytes, sign-in and the like are written by hand in `transport.py` and listed in
  `TRANSPORT_ONLY` with the reason.
- An operation that an agent may use is listed in `web/interfaces/scopes.py`. What is not
  listed is refused. `DEVICE` in the same file lists what a device signed in with a code may use
  (`test_devices.py`).
- Every agent session pays for the tool list before its first call, so its length is limited
  (`test_mcp_budget.py`). Extend a tool before you add one, and keep its description within
  250 characters.

Checked by `test_parity.py`, `test_openapi.py`, `test_token_scopes.py` and `test_access.py`
in `backend/tests/web/`. The types of the dashboard, `frontend/src/api/schema.d.ts`, are made
from the same functions: `npm --prefix frontend run api:gen` writes them, and CI refuses old ones.

## Changes to data

- An update or delete of a record names the `expected_version` it read. An old one is
  refused with 409 and `details.current_version`, so nobody overwrites a change they have not
  seen.
- A create takes an `idempotency_key`, so a repeated request makes one record.
- A call for several records takes `items` and answers with a `BatchResult`. A bad item fails
  alone and does not stop the others.
- A change and its entry in the change log (`store/events.py`) go into one transaction. The
  entry has who did it and which fields, never the content.
- A PDF revision of a CV or letter is final once its file is stored. A change is a new
  revision: a person must be able to see what they sent.
- A file belongs to exactly one record.
- Putting a job aside can be taken back. Deleting for good is a separate operation, only for
  the owner.
- A line that an agent writes under Rules for agents counts only after the owner accepts it
  (`test_program_limits.py`).
- Some decisions are the owner's alone, and an agent is refused: approving a fact or
  withdrawing the approval, changing what an approved one says, merging jobs, and making or
  restoring a backup (`test_owner_fields.py`, `test_parity.py`).
- A refusal is a `DomainError` with a code and a sentence that says what to do next.

## The door for a phone

`web/phone.py` opens chai over HTTPS in the private networks the person confirmed, in the same
process as the listener on 127.0.0.1. Every request through it is marked in its scope
(`scope["phone"]`), and `phone.check` comes before everything else.

- It serves only the page and `/api/v1`: no password, no key, no MCP. A phone signs in with a code.
- Only the browser at the computer that is signed in with the password has the switch.
- A network the person did not confirm stays closed. A restore and a copied database open none.
- Try it only in a network namespace of its own or on 127.0.0.1 (`test_phone.py`).

## Keeping the computer awake

On a Mac and in GNOME, `web/awake.py` runs one fixed program of the system while the switch is on
and the computer has mains power. It changes no setting, leaves a closed laptop alone and ends with
chai, also after a crash. Other desktops have no switch. Never run the real program in a test
(`test_awake.py`).

## Applications

- Circling a job and starting its application are one step, whichever of the two is called
  (`test_shortlist.py`).
- To apply again for the same job, the earlier application has to be closed first. The service
  says so, and a unique index stops what gets past it.
- Only the owner records that an application was sent (`test_owner_fields.py`). Nothing
  closes by itself (`test_outcomes.py`).
- Whether an application is ready to send is worked out in `store/readiness.py`, from its papers
  and open requirements. Nobody sets it (`test_readiness.py`).

## What an agent says about an ad

- An answer is `fits`, `maybe` or `no_fit`. Only quotes found in the ad can be marked. A
  `no_fit` needs at least one such quote. An incomplete ad cannot be `fits`. Keep references
  only to lines the check received. Only `rules_out` names the words that break a line in
  the current form (`test_verdicts.py`).
- An answer sorts new jobs and does nothing else. The person can overrule it.
- The person allows a harness with one account once, for everything. Automatic checks have their
  own switch. The harness, the account and the daily limit are checked again before each ad is
  handed over (`test_matching_queue.py`).
- Automatic checks leave most of the plan to the person: `judging/reserve.py` has the limits.
  What the person starts is never held, and a plan that cannot be read stops nothing
  (`test_plan_reserve.py`).
- A job the owner asked to check (`judging/wishes.py`) passes the limits that chai sets itself and
  the off switch, never the permission, the account, a pause or a limit of the harness. One
  press gives at most one run that reads the ad (`test_asked_jobs.py`).

## The harness and the `chai` command

- The service runs no model, browser or TeX and no code that an agent wrote. It starts chai's
  own command, which starts Claude Code, Codex or Antigravity as a separate process
  (`assistant/helper.py`, `test_architecture.py`). The service itself calls a harness
  only for its version, its sign-in, how much of the plan is used (`assistant/plan.py`),
  which models are available in Antigravity, and to delete a talk that chai started.
  It sends no prompt in any of these.
- A run gets an empty folder outside Git and no password or token from chai. Claude Code
  and Codex save no session, and the conversation of Antigravity is deleted after the run.
  Only a run with a `talk` saves one, as in both chats (`desk/saved_talk.py`). It ends once the
  person hides, deletes or sets to ask first a fact that went with it, and the one of an application
  also with the stamp Applied. Changed or deleted Writing rules and form questions only go along as
  new. What they take back in Profile chat stays in its own talk, and the newest profile goes along
  without it (`test_profile_chat.py`, `test_profile_decisions.py`, `test_chat_talk.py`). Delete only what
  chai started, by its exact ID and once no chat names it, never by folder or pattern (`assistant/talks.py`, `test_talks.py`). Warn the owner if the ID is missing or deletion fails.
  For a separate public question, allow web search only. Local tools must not
  read or write files, start programs or reach the network. chai gives that run no personal
  data or connection to chai. Codex may add its own global instructions, so the question
  for the harness names them. Request cached search and reject the run if Codex warns
  that it changed the settings. Check answers before storage
  (`test_preparation_harness.py`, `test_web_run.py`, `test_verdicts.py`).
  Antigravity starts personal hooks and tool servers, so the question for the harness names
  them.
- chai counts what each agent run used (`ai_runs.py`): a run the person started begins and
  ends through `helper.begin` and `helper.end`, and a job check is counted by its
  `matching/report` (`test_ai_runs.py`).
- Start a harness, or the browser that prints a CV, with `execute` in
  `assistant/process.py`. It ends the program and what that started (`test_process.py`).
- `chai` runs from the checkout as `uv run chai` and uses the REST API. Only `start`, `stop`,
  `status` and `update` also use a private local socket. An update checks for work, reads
  the settings for the restart, asks for a backup and confirms the stop there.
- `uv run chai`, `chai dashboard` and the demo first install and build what is missing or old
  (`web/build.py`). `python -m chai` alone does not, and with `CHAI_FRONTEND` set none does.
  No start replaces a dashboard that a running chai serves.
- The MCP server is called `chai-mcp` in every client's configuration.

## Style

Ruff formats and checks the code. Public functions and anything that is not obvious have a
docstring. Comments name a constraint or a trap. Every call that can hang has a timeout.
