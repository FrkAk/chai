<img alt="A snowy street in pixel art: a chai house with the sign CHAI, a cat and the buildings of applications" src="docs/images/street.svg" width="100%" height="312">

# Chai

Chai finds new jobs that fit what you want, helps you make a true CV for the ones you choose, and keeps track of every application.

<img alt="Chai in use: a job that fits is circled, its CV is read on the desk, and the application is stamped Applied" src="docs/images/tour.gif">

It runs on your own computer, and you use it in your browser: [start it](#start). The name is said like the Turkish *çay*, tea.

## What it does for you

- **Finds jobs early.** While it runs, chai looks for new ads on company pages and job sites throughout the day. You can add the careers page of a company you like or a search for "AI engineer" in your city.
- **Says why a job fits.** You write what you look for and what you rule out. Claude Code, Codex or Antigravity can check new ads and answer Fits, Maybe or Doesn't fit, with the reason.
- **Tells you about the employer.** If you allow it, an agent searches the web for what is known about a company and shows its sources.
- **Makes a true CV.** When you want to apply, an agent writes the CV for that job from the facts you have checked. Open a line to see the facts behind it, change what you like, and read the PDF before you use it.
- **Helps with their form.** Paste a question from the application form, and an agent helps you answer it from your facts. You copy the answer yourself.
- **Keeps track.** Each application has a building on your street, with its papers, dates and answers.

**No API key needed.** Chai uses your account in Claude Code (Anthropic), Codex (OpenAI) or Antigravity (Google). Job checks count toward your plan limit and pause when much of it is used. You can change the [model and effort](docs/your-ai.md) in Settings. Without a supported sign-in, you sort the jobs yourself and add your own CV as a PDF.

<p>
<img alt="An ad in Jobs, with the words that show why it fits" src="docs/images/job-fits.png">
</p>

<p>
<img alt="The finished CV on the desk, beside the three steps to send it" src="docs/images/cv-desk.png" width="540">
<img alt="Street on a phone, with what to do today" src="docs/images/street-phone.png" width="248">
</p>

## Start

You need Linux or macOS, Git, [uv](https://docs.astral.sh/uv/) and [Node 26](https://nodejs.org/) or newer. To make CVs, you also need Chrome, Edge, Brave or Chromium.

<!-- quick-start: the same command as in docs/start.md (test_docs.py) -->

```bash
git clone --branch stable https://github.com/FrkAk/chai.git && cd chai && uv run chai
```

The first start installs and builds what chai needs, which takes a few minutes. Then your browser opens.

> **Only look around?** Write this in place of `uv run chai`, or run it later in the chai folder. It shows an invented person's job search. Open the link it prints. Ctrl+C stops the demo and deletes it.
>
> ```bash
> uv run python -m chai demo --port 8090
> ```

<!-- /quick-start -->

[Start](docs/start.md) leads you through the first steps.

## What stays yours

Your [profile](docs/profile.md), CVs, jobs and applications are in one folder on your computer. Text goes to Anthropic, OpenAI or Google only after you allow it, and chai shows you first what is sent. See [what goes](docs/your-ai.md). A [connected agent or script](docs/your-harness.md) can read more.

Chai never applies for you and never writes to an employer. You send each application yourself.

## Read more

- [All guides](docs/README.md)
- [Security](SECURITY.md)
- Do you want to change chai? Read [Contributing](CONTRIBUTING.md).

[MIT license](LICENSE). [Credits](UPSTREAMS.md).

<img alt="A glass of tea, books and a cat" src="docs/images/desk.svg">
