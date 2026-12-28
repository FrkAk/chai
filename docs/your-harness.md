# Your own harness

A harness, such as Claude Code or Codex, or a script can work in chai, for example to draft a letter with you.

A connected agent or script can read your contact details, facts, notes and papers.
Your harness may send what the agent reads to its AI provider.
Only facts you have hidden stay closed to a **Help me** key. Chai itself cannot apply for you or write to an employer,
but it cannot control what the harness or script does elsewhere on your computer.

Ads come from strangers, and some try to give orders to agents. Chai removes hidden text and marks what comes from
outside. An agent can still follow such an order. Use [chai's own folder](../examples/operator-workspace/README.md) for your
harness, and let it ask before it runs commands. If it may use a browser, a browser profile without your mail and other
sign-ins is safer.

Chai opens no address that an agent or script with a **Help me** key names. If it adds a job by its link alone, press
**Load the ad** on the job's page. A feed or an unknown careers page waits under **Where jobs come from** until you press
**Start it**. Look at the address first. On a new chai, check **Street** for **Go to Start** too.

## Connect it

To connect a harness such as Claude Code or Codex without that folder, open **Settings › Connections**.

1. Make a key and choose what it may do:
   - **Help me**. Choose this for a harness. An agent can replace your lines in **What I look for** and remove
     recorded replies.
     It can also replace your lines in **How to write for me** and **Facts about me**.
     Chai keeps your old list until you press **Put it back** or **Keep current list**.
     It can circle jobs, put them aside, write facts and add papers.
     It cannot delete jobs, profile entries or papers for good, stamp **Applied**, change your password
     or reach your backups.
   - **Everything**. Use this only for your own scripts, which get full access and can delete jobs for good.
     MCP refuses this key.
2. On **Copy your key**, press **Copy**. Chai shows the key only this once.
   Paste what you copy into your shell file, then open a new terminal.
   If you closed the sheet without copying, press **Take it back** beside that key, then **New key**.
   The copy includes `CHAI_TOKEN` and, if chai uses a different address, `CHAI_URL`.
   You can copy that address again from **Connections**.

3. Go to the folder where you want to use chai, and add chai to your harness:

   ```bash
   claude mcp add --transport http chai-mcp http://127.0.0.1:24240/mcp/ --header 'Authorization: Bearer ${CHAI_TOKEN}'
   codex mcp add chai-mcp --url http://127.0.0.1:24240/mcp/ --bearer-token-env-var CHAI_TOKEN
   ```

   Claude Code then knows chai in this folder only. Codex knows it in every folder.
   If chai gets another port, remove `chai-mcp` and add it again.

4. `claude mcp list` or `codex mcp list` then shows `chai-mcp`.

A key works for 30 days. **Take it back** ends it at once.

## Ask the agent

- "Go through my new jobs."
- "Draft a letter to Lindenhof Robotics."
- "Undo what you did yesterday."

It reads your sentences on **What I look for** and **How to write for me**, and the **Rules for agents** in the settings.
A rule that an agent writes waits there until you press **Accept**. **What else you can ask** has more. To make a PDF
from a LaTeX design it needs [Tectonic](https://tectonic-typesetting.github.io) on your computer. Chai's own folder also
needs bubblewrap on Linux, so that the design sees no other file of yours.

New facts that an agent adds to **Profile** wait there until you say that they are true.

## Write a script

The REST API is at `http://127.0.0.1:24240/api/v1`, with the key as a bearer token. The running chai describes each
call at `http://127.0.0.1:24240/api/docs`. An **Everything** key works here, but not over MCP.

```bash
curl -H "Authorization: Bearer $CHAI_TOKEN" "http://127.0.0.1:24240/api/v1/jobs?limit=5"
```

`uv run chai --help` in the chai folder lists commands for the terminal.

From [chai's own folder](../examples/operator-workspace/README.md), Claude Code can also work on a schedule.
