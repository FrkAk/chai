# Claude Code, Codex and Antigravity

Chai uses your account in Claude Code, Codex or Antigravity, the harness that runs the agent. No API key
needed. Each job check counts toward your plan limit.

By default, Codex checks jobs with Terra and writes with Sol. Company and chat web searches use Luna.
Claude Code starts with Sonnet for job checks and Opus for the rest. Effort starts at medium except for Codex web searches.
To use less of your plan, choose Luna or Haiku for job checks in Settings.
For Antigravity, chai starts with Gemini Helium at medium effort. Other models may appear after you allow
Antigravity to check jobs or look up companies.
If the model or effort changes, chai asks again before the next company search.

Without a supported sign-in, sort jobs yourself and add PDFs.

## Turn it on

1. Install [Claude Code](https://code.claude.com/docs/en/overview),
   [Codex](https://developers.openai.com/codex/cli) or
   [Antigravity's command line](https://antigravity.google/docs/getting-started/?tab=cli).
2. Sign in, in a terminal: `claude auth login`, `codex login` or `agy login`.
3. In **First steps**, choose one and press **Use**. Chats, new CVs and search suggestions ask
   again only after you change the harness or account, or restore a backup. **Take back** is in
   **Settings** under **AI**.
4. For job checks, check the account under **See what goes** in **First steps** or **Settings**.
   In **Review**, untick any lines you want to keep here. **Back to review** keeps your choice until
   you leave the page. In First steps, **Start search and checks** or **Start job checks** gives permission.
   Your employer may see what goes through a work account.

Job checks read plan usage. Changing accounts requires permission again.
If you switch Codex workspaces, check the sign-in and allow the request again, even if
the email address is the same.

If job checks stop because Codex reported a warning, check your Codex settings, then press
**Try again** in **Settings** under **AI**. Chai saved no new answer. The run still
counts toward your daily limit because Codex may have received the ad.

## What it gets

| When | What goes to Anthropic, OpenAI or Google | When chai asks you |
|---|---|---|
| Job check | The ad, your wishes, languages, background, ticked facts and up to eight earlier decisions with reasons | Once, until turned off |
| Company search | Company name, city, careers address | Once, under **Company searches** in **Settings**, until stopped |
| Search suggestions | What you look for and rule out, your languages, titles and skills from checked lines or unchanged ones from imports without AI (jobs without an employer only if checked), never lines you unchecked | Once for each harness and account |
| Old CV | The lines you leave in the preview | Each time |
| New CV (one request) | Ad, checked facts in any language, **What I am** from Profile, ticked **In short** texts, Writing rules for CVs and your wish | Once for each harness and account |
| Desk chat | Ad, questions, checked facts, Writing rules except those for CVs, talk and company findings. Chai may send the last complete draft for a second read. | Once for each harness and account |
| Profile chat | Visible checked entries, employers, facts, skills, languages, wishes, gaps from job checks and the talk. Chai can ask again once if the answer has the wrong form. | Once for each harness and account |

The last five allow switching harnesses.

Desk chat search starts on. Your yes to the harness includes searches with company, title, attached question and current message. Search words can reach other sites.

Chai removes your name and contacts. Names like Will can disappear from sentences too. Check for missed details. Job checks keep employer contacts.

Background leaves out your employers and schools. Titles, lines, wishes and reasons keep names. Untick what should not go. If chai cannot see which account the harness uses, it checks no jobs: update the harness or sign in again.

In **Facts about me**, tick your work permit and lowest pay to send them with each ad.
To add them later, choose **Look at the text** in Settings, then **Allow this text**.
If you edit or remove a ticked line, it stays out until you allow it again.

Your files and notes stay here unless a [connected agent or script](your-harness.md) reads them.
Profile chat leaves out saved pay, notes and files. What you type goes with the chat, including pay.
Chai removes contacts it recognizes. Choose **See what goes** to check the text.
Codex can add `AGENTS.override.md` or `AGENTS.md` from its folder. Chai cannot stop that.

Hooks, tool servers and plugins of your own Antigravity may start with each run. Before you agree, chai
lists those it finds, or says that it could not see them.
After the run chai deletes its own Antigravity conversation from this computer, and warns you if it may remain.
Google [stores what Antigravity gets](https://antigravity.google/terms/) and uses it to improve its products.
People who work for Google may read it. You can change the use in Antigravity's settings.

## It can be wrong

Ads can fool an agent. Read the ad and sources **At this employer**.

## How much of your plan it uses

Daily checks start at 150, up to 5,000. At the limit, **Go on** allows the same
number of checks again for 24 hours.
Street shows how many ads are waiting for a first check.
Chai skips ads older than 14 days during automatic checks.
On your computer, chai looks for words from your job titles and profile in new ads and usually checks the closest matches first.
Every fifth automatic check can go to the oldest waiting ad or a random one.
When an ad, your wishes or your profile change, checking a job again uses another check.
Promising jobs come first.
Under **AI** in **Settings**, you can see how many checks count against your limit for the last 24 hours
and change the model, effort and daily limit. If your plan does not include
a model, choose another there. If the harness does not recognize the effort option, update it.

The harness you chose for job checks is shown first. A harness allowed to run company searches
also stays in view. Open **Other harnesses on this computer** for the rest.

**Model and effort** offers to check jobs again when you change the model or chai changes its
default. Press
**Check again** to put those jobs after new ads. Checks count toward your daily limit.
Ads older than 14 days drop out of the queue. The old answers stay until you get new ones.

Checks stop at 30% of a 5-hour limit or 60% of a weekly one, and again at 85% of either,
unless you press **Go on** under the header, in the teapot or in Settings › AI.
At 40% of the week you can **Stop** them there. After Go on, chai asks again at each further 10% up to 70%,
and stops once more at 85%.
A single job you ask to check now can still go ahead. Settings shows the usage.
