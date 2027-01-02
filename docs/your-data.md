# Your data

Everything is in one folder on your computer: `~/.chai`. The folder is hidden. It holds your jobs, facts,
applications, papers and backups. The files are not encrypted, so protect your computer.

You need no account for chai, and it sends no usage numbers. It opens reviewed sources for your places, sites you add
and addresses you paste. Some get your search words. If you allow it, it also uses [Claude Code, Codex or Antigravity](your-ai.md).

Chai checks GitHub daily for updates unless you turn this off in Settings. GitHub sees your IP address but gets
no job search data.

## When your computer stops

After a power cut or a restart, run
`uv run chai`, and it goes on where it was. Only a CV that was being made or read has to be started again.

If chai asks **Go on with this data**, it is not sure that it has your latest state. Look whether your last changes
are there. If they are, go on. If not, put a backup back.

## Backups

Chai makes a backup each day while it runs, and keeps the last three in `~/.chai/backups`. They are on the same
computer, so they are gone if it breaks or is stolen.

Press **Download a backup** in **Settings › Your data** now and then, and keep the file somewhere else. It holds
your job search, papers and sign-in data, and is not encrypted.

**Restore a backup** replaces your job search data. Your password and your choice about daily update checks stay
as they are. Afterwards:

1. Look at your jobs and applications, then press **Go on with this data**.
2. Turn your sources on, and confirm the reviewed sources again.
3. Allow AI again.
4. Make new keys for your harnesses and scripts, and open chai on your phone again.

To move to another computer, download a backup, install chai there and restore it.

## Get a new version

Press **Update now** on Street or in Settings. Chai downloads the update from GitHub, npm and PyPI, saves a backup and
restarts. **What's new** stays in Settings.

To update by hand, first run `uv run chai stop` in the chai folder.

If you installed chai before version 0.1.1, run these once in the chai folder:

```bash
git fetch
git switch stable
```

Run this in the chai folder to get the newest release:

```bash
git pull
uv run chai
```

The start builds the new dashboard. If that fails or Node is too old, chai says so, keeps the old one and tries again
at the next start.

Download a backup first. If a new version has to change the database, it keeps a copy of the old one.
**Your data** shows it as **Copy before an update**. An older version cannot open the changed database.

## I lost my password

Nobody can reset it, but you can choose a new one and put your data back. Everybody who can use your account on this
computer can do the same.

1. Stop chai: `uv run chai stop`.
2. Move your data out of the folder: `mv ~/.chai/chai.sqlite ~/my-chai.sqlite`
3. Start chai: `uv run chai`. It is empty now. Choose a new password.
4. Open **Settings › Your data**, press **Restore a backup** and choose `my-chai.sqlite` from your home folder.
5. Sign in with the new password and follow the four steps under [Backups](#backups).

When everything is there, delete `my-chai.sqlite`.

If you still know your password, change it in **Settings › Password and look**. This signs you out in every
browser and device.

## Take your records out, or remove everything

**Your data** also gives you all records as one JSON file, without your PDFs.

To remove chai, stop it, then delete the folder `~/.chai` and the folder where you installed it. This also deletes
the backups in it. If you connected a harness, run `claude mcp remove chai-mcp` in the folder where you added it,
or `codex mcp remove chai-mcp`. Backups that you downloaded, and what the AI provider already got, stay where they are.
