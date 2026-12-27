# A folder for a harness

Start Claude Code in a copy of this folder. It can read the copy, use chai, write in `.local/`
and run `chai-files`. It asks before anything else. It can also do your job
search every morning. Other harnesses can work here too, with their own
settings for what they ask. You can connect a harness without this folder too:
**Settings › Connections** in chai shows how.

## Set it up

You need Python 3.9 or newer and a harness that speaks MCP: Claude Code, Codex,
Cursor, VS Code with Copilot, Gemini CLI or opencode. To make PDFs from LaTeX it
also needs [Tectonic](https://tectonic-typesetting.github.io) and, on Linux,
bubblewrap.

```bash
cp -R examples/operator-workspace ~/job-search
cd ~/job-search
python3 .agents/scripts/sync.py --url http://127.0.0.1:24240   # where your chai runs
```

In **Settings › Connections** make a key that may **Help me**. Then start your
harness:

```bash
python3 .agents/scripts/launch.py claude     # or codex, cursor, code, gemini, opencode
```

It asks for the key, checks it and hands it to the harness. The key is written to
no file, so you are asked again next time unless `CHAI_TOKEN` is set.

Say "Set up chai with me from my CV", or, if chai is set up already, "Go through
my new jobs". The harness may send what the agent reads in chai to its AI
provider. Some harnesses can run a model on your computer instead.

## What it may do

Ads come from strangers, and some try to give orders to agents. So
`.claude/settings.json` lets Claude Code do only three things without asking: use
chai, write in `.local/`, and run `chai-files`. That command moves files between
`.local/` and chai and makes PDFs there, and does nothing else. Claude Code
applies the file once you have started it here and trusted the folder.

Agents follow some files they find by themselves: `CLAUDE.md`, `AGENTS.md` and
what is in hidden folders. So that a stranger's text cannot become such a file,
neither Claude Code nor `chai-files` may write one in `.local/`.

Chai opens no address that the agent names until you say so. The agent can still
search the job sites chai knows and follow companies there. An agent that an ad has
fooled could put something about you into the search words.

When it asks to run something else, read the command first. If it may use a
browser, a browser profile without your mail and other sign-ins is safer.

A LaTeX file can read any file you can read and print it into its PDF. So
`chai-files` makes PDFs only with `bwrap` (package `bubblewrap`, on Linux), which
shows the LaTeX file nothing but its own folder. Without it, on a Mac for example,
your harness asks you before it runs Tectonic. Then look at the PDF before you send
it. The run every morning makes no PDFs there.

## Every morning

`schedule/run-job-search.sh` does your job search once and writes the report to
`.local/reports/`. It uses Claude Code with the permissions above and refuses
everything else. Your own settings and other connected servers stay out of it.
There is no such run for Codex yet. Something has to start it:

| Computer | Files in `schedule/` |
|---|---|
| Linux with systemd | `chai-job-search.service` and `chai-job-search.timer` |
| Other Linux | `crontab` |
| Mac | `local.chai.run-job-search.plist` |

Each file says at its top how to install it. Give the schedule a key of its own.
A key ends after 30 days, and the runs fail until you put in a new one. Chai has
to be running at that time. Stay with the first run and read its report.

`chai-match.service` does another job: it only says which new jobs fit, as soon
as they come in, and runs from your chai folder.

## Skills on disk and over MCP

Restart chai and reconnect your harness. Over MCP it reads the skills from chai.
Ask the `chai` skill to undo a change or tidy up. The schedule is in
`run-job-search`, and `track-applications` says what to send first.

If your harness needs skills on disk, fetch them once and after each update.
Claude Code and Codex share the copy in `.agents/skills/`. Run

```bash
python3 .agents/scripts/launch.py python3 .agents/scripts/fetch_skills.py
```

This replaces the skills chai fetched and removes those it no longer lists.
Keep your own skills in separate folders. Restart your harness after the update.

## Special cases

- **A certificate of your own** (a private certificate authority): put it at
  `certs/chai-ca.pem`, or name the file in `CHAI_CA_FILE`.
