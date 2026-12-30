# Working on chai

chai is a job search program that runs on a person's own computer: a Python service with one
SQLite file, a dashboard, and an MCP server for the person's own harness. This file is for
everybody who changes chai, person or agent. How to build and check is in
[CONTRIBUTING.md](CONTRIBUTING.md).

## What must always hold

- chai never applies for a job and never writes to an employer, a recruiter or a referee. Do
  not build it, not even switched off.
- Use invented people, companies, ads and papers. The reviewed directory lists real employers'
  public job boards. Never read or use the workspace, CV, mailbox or login files of the person
  at the computer.
- Every request that chai makes to a job site goes through the shared gate, which keeps to the
  limits of the site. A connected agent may open the page of an ad with its own browser.
- Business rules live in the services. Dashboard, REST and MCP show the same operations, and an
  agent or script can do only what its token allows.
- An older version of a record never overwrites a newer one, a stored CV or letter never
  changes, and only the owner deletes for good. The owner is the person whose job search it is.
- A CV holds only facts the person gave. If one is missing, chai asks.

## Read before you change something

Claude Code loads these files by itself. With any other harness, read the first two always and
the others when the work touches their part.

| File | Read it for |
|---|---|
| [layout.md](.claude/rules/layout.md) | Which folder holds what, and what may import what |
| [safety.md](.claude/rules/safety.md) | What chai must never do, personal data, credentials |
| [server.md](.claude/rules/server.md) | Anything in `backend/chai`: operations, REST, MCP, harnesses, the `chai` command |
| [database.md](.claude/rules/database.md) | Tables, queries, upgrade, backup, restore |
| [sources.md](.claude/rules/sources.md) | Job sites, collecting, the gate |
| [SOUL.md](.claude/rules/design/SOUL.md) | Anything a person sees: what chai feels like, what each object means, how it talks |
| [interface.md](.claude/rules/interface.md) | Anything in `frontend`: pages, parts, look, pictures |
| [tests.md](.claude/rules/tests.md) | Writing and running tests |
| [texts.md](.claude/rules/texts.md) | Every word a person or an agent reads: screens, errors, guides, skills |
| [reporting.md](.claude/rules/reporting.md) | You help somebody who uses chai and is not a maintainer: report a fault or a wish, do not only repair their copy |

`skills/` and `examples/operator-workspace/AGENTS.md` instruct agents that use chai. They are
not rules for developing it.

## How to work

- The running program is the reference: `/api/openapi.json` for REST, `tools/list` for MCP.
- For more than a small change, write a short plan first: the goal, what changes and how you will
  know that it works. The maintainer agrees before you build.
- Find the cause before you repair something. Look at how the code and other open source projects
  solve the same thing.
- What people meet in ordinary use comes before rare cases.
- The model judges and words things. The code stores, counts, checks and shows. Add no word lists
  and no fixed rules for one language, trade or country.
- A prompt gives the goal, the input, the limits and the form of the answer, and nothing more. Show
  the maintainer a new or changed prompt before you build on it.
- Do what was asked, with the smallest change that does it. Add no setting, layer or helper that
  has only one user. List other work worth doing at the end and leave it alone.
- Check what a review, an issue or another agent says against the code before you follow it.
- When a rule, the code and the task disagree, say in the pull request what does not match. Do
  not guess.
- Run the tests of what you changed, once. At the end run the checks in
  [CONTRIBUTING.md](CONTRIBUTING.md#check-a-change). Repeat a passing check only if a later
  edit can affect its result. Run `-m performance` only when asked. For a fault that is hard
  to reproduce, or a migration, test as much as it needs. Never weaken a test or raise a limit to make it pass.
- You are done when the checks pass and the guides and skills still say what chai does. If a
  decision is the maintainer's and nobody answers, do the rest, leave that part and name it.
- At the end say what is done, what is weak and what you could not check.
- Somebody who did not build a change reviews it. For the work of an agent this can be another agent.
  Only trouble in ordinary use, lost or leaked data, a broken safety rule or a false sentence holds
  a change back. The rest becomes an issue.
- Do not merge, publish or deploy anything unless your task says so.
