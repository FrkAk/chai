# Start

Chai runs on your own computer, with Linux or macOS, and you use it in your browser.

## What you need

- Git, to get chai.
- [uv](https://docs.astral.sh/uv/getting-started/installation/), which also brings Python.
- [Node 26](https://nodejs.org/) or newer.
- For a CV made by chai: Chrome, Edge, Brave or Chromium.
- If you want help from an AI: [Claude Code, Codex or Antigravity](your-ai.md). You can add it later.

## Install

<!-- quick-start: the same command as in README.md (test_docs.py) -->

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

If no browser opens, open the link from the terminal. It works once, for two minutes.
If chai asks for a setup code, type `uv run chai` again to get a new link.

Choose a password with at least 10 characters and keep it in a safe place. Nobody can send you a new one.

## First steps

Only your name is needed. **Go on tomorrow** keeps what you have.

1. **AI.** Which one may help, if any.
2. **Your CV.** With a connected harness, bring an old CV and choose what to add to your profile. Without one, press **Add work** to type an entry.
3. **You.** Name, work, place, languages and who walks your street.
4. **Where to look.** Reviewed sources start in your places. Add a company, a search or one ad.
   For one ad, choose **I have one job already**, then **Add a job**. Paste the address or text and
   press **Read it**. Check the details and press **Keep it**. The job appears in **Review**.
5. **Review.** Look over your profile, wishes and sites. **Check my facts** lets you correct a line.
   Automatic visits wait until you start. **Test it** looks at the sites you selected right away.
   For job checks, press **Start search and checks**.
   To search without checks, choose **Without AI**, then **Start looking**.
   **Go to Start** on **Street** takes you back.

Read the ads in **Jobs** and press **Circle it** on one you like.

## Every day

- `uv run chai` in the chai folder starts chai, or opens it when it already runs.
- You can close the browser and terminal. Chai runs unless your computer sleeps. **Settings** can keep plugged-in Macs and GNOME desktops awake.
- To run chai in the background when you sign in to your computer, turn on **Start chai at login**
  in **Settings → Job sites and version** or run `uv run chai at-login on`. No browser opens.
- Chrome (**Install** in the address bar) and Safari from macOS 14 (**File › Add to Dock**) can give the running
  chai its own window.
- `uv run chai stop` stops it. `uv run chai status` says whether it runs.

## On your phone

In **Settings → Password and look**, turn on **Open chai on my phone** and scan the QR code. The phone must be in
the same network. In another one chai stays closed until you open it there.

The phone warns you first: the connection is encrypted, but it cannot check whose computer answers. Go on only in a
network you trust, and if the warning names the address in Settings. Where you type the code, check the computer's
name too.

## If something does not work

**Chai is still running but cannot find its folder.** Put the original `~/.chai` folder back or reconnect
its drive, then run `uv run chai stop`. If you cannot put it back and the command shows a line that
begins with `kill`, type that line. If it shows none, restart your computer.

**Another program uses the address.** Choose another port, and use the same line each time:

```bash
CHAI_URL=http://127.0.0.1:8090 uv run chai
```

**Safari does not find chai.localhost.** Before macOS 26, open `http://127.0.0.1:24240`.

**Chai finds no Chrome for the PDF.** Install one of the browsers above, or get a small one that only
chai uses:

```bash
PLAYWRIGHT_BROWSERS_PATH=~/.chai/browsers npx --prefix frontend playwright install chromium-headless-shell
```

**Chai does not start.** The terminal shows the last lines of its log. The whole log is in `~/.chai`.
Before you show it to anyone, take out your own details, setup codes and sign-in links.
