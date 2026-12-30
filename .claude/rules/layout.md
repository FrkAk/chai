# Which folder holds what

chai is one Python service with one SQLite file, and a React dashboard that talks to it
over REST. An agent works with the same data over MCP.

| Folder | What it holds |
|---|---|
| `backend/chai/jobs/` | Job ads: reading them from job sites (`collectors/`, `discovery/`), what an ad states (`evidence/`), duplicates, search, an agent's answers about an ad (`judging/`, `verdicts.py`), where a new job stands (`groups.py`) |
| `backend/chai/career/` | The person's facts, wording and preferences, reading them from a CV, and what an agent may read of them (`outgoing.py`, `background.py`) |
| `backend/chai/desk/` | Papers: revisions, files and their text (`documents/`), and the CV made for one job |
| `backend/chai/street/` | Applications: stages, replies, notes, history, statistics |
| `backend/chai/assistant/` | Finding and starting Claude Code, Codex or Antigravity, and serving `skills/` |
| `backend/chai/store/` | The database: layout, transactions, change log, backup, restore |
| `backend/chai/web/` | HTTP, sign-in, MCP, building the dashboard before a start (`build.py`), and one function per operation in `interfaces/` |
| `backend/chai/cli/` | The `chai` command. It runs outside the service |
| `backend/chai/demo/` | The demo workspace of an invented person |
| `backend/chai/*.py` | What several folders share. `workspace.py` puts the services together, `worker.py` runs what is due |
| `backend/tests/` | Tests, in the same folders as the code |
| `backend/measure/` | Scripts that measure harness answers on invented data. Run from the root with `PYTHONPATH=backend/tests` for the shared fixtures |
| `frontend/` | The dashboard and its tests |
| `frontend/src/screens/` | Pages such as `street/` and `profile/`, and shared harness controls in `ai/` |
| `.claude/rules/design/` | Dashboard design rules |
| `skills/` | Instructions for agents that use chai. Part of the product, not rules for developing it. The same holds for `examples/` |
| `backend/chai/_vendor/` | Code of other projects |
| `scripts/` | Checks and tools a developer runs, including the drawing kit in [art/](../../scripts/art/README.md) |

"Owner" in the code is the person whose job search it is. In access checks, "agent"
means a caller with a scoped token. The log shows `agent:<token name>` even for a script.

## What may import what

- Folders import in one direction: `store`, `career`, `jobs`, `street`, `assistant`,
  `desk`, `web`, `cli`. Each may use only some of the ones before it; `FOLDERS` in
  `backend/tests/test_architecture.py` is the exact list. A circle would make it
  impossible to change one area alone.
- A name that two folders need goes into a shared module beside them. Shared modules
  import no folder, except `__main__.py`, `workspace.py` and `worker.py`.
- Services never import FastAPI routing, MCP or `web/interfaces/`, so that REST, MCP and
  tests use the same rules.
- The service never imports the modules that run outside it: `cli/`, `desk/render.py`,
  `assistant/harness.py`.

`test_architecture.py` reads the imports and checks all of this.

## Code of other projects

Keep `backend/chai/_vendor/` unchanged so it can be compared with a later version.

Anything copied from elsewhere keeps its license and gets a line in `UPSTREAMS.md`.
