# Contributing

Found a fault, or missing something? Open an issue and describe what you wanted to do. Keep
real CVs, letters, keys, databases and personal data out of public issues. Report a security problem as
[SECURITY.md](SECURITY.md) says. The [code of conduct](CODE_OF_CONDUCT.md) applies everywhere
in this project.

Pull requests come from people the maintainer has added to the project. If you want to help and
are not one of them yet, say so in an issue. Before a larger change, open an issue first, so
that nobody works for nothing.

## Run it

You need Linux or macOS, [uv](https://docs.astral.sh/uv/) and Node 26 or newer. uv gets
Python 3.14 if you do not have it.

Use a free port. If port 24240 is taken, set
`CHAI_URL=http://127.0.0.1:8090` for the dashboard command below. A running Chai at the
chosen address keeps its own workspace and ignores `--database`.

Clone `main` to develop chai. In the clone, choose an empty development folder outside Git for
`CHAI_HOME`. Job checks need it even when the database is in the checkout.

```bash
export CHAI_HOME="$HOME/.chai-development"
uv run chai dashboard --database data/development.sqlite
```

The first start installs and builds what chai needs, and a later one does it again for files that
changed. Open the dashboard address and enter the setup code from the terminal. The default
is http://chai.localhost:24240. If Safari cannot open it, use http://127.0.0.1:24240. Git ignores
`data/`, and with `CHAI_HOME` set, chai leaves your own workspace in `~/.chai` alone.
Press Ctrl+C in the terminal to stop the dashboard.

To try an invented workspace, run `uv run python -m chai demo --port 8090` on a free port
and open the link it prints. Ctrl+C stops the demo and deletes its workspace.

With your development Chai running, run `npm --prefix frontend run dev` in a second terminal.
If you set `CHAI_URL` for Chai, set it to the same value there. Open http://127.0.0.1:5173.

## Change it

Read [AGENTS.md](AGENTS.md) first. It says what must always hold and names the rules for each
part. You are responsible for what you send in.

## Check a change

New package versions in a pull request must be at least seven days old. For an urgent
security fix, list the exact package and version in `scripts/check_package_age.py` and
explain the exception in the pull request.

```bash
uv sync --locked
npm --prefix frontend ci
uv run ruff check backend scripts
uv run ruff format --check backend scripts
uv run pytest -n auto
uv run python scripts/bump_version.py --check
npm --prefix frontend run api:check
npm --prefix frontend run build
npm --prefix frontend run budget
npm --prefix frontend run format:check
npm --prefix frontend run lint
npm --prefix frontend test
```

- **Dashboard:** also run the browser tests of the pages you changed.
  [The test rules](.claude/rules/tests.md) say how.
- **An operation or an API data model:** `npm --prefix frontend run api:gen`, and commit the result.
- **Making or printing a CV:** `uv run pytest -m renderer`. It needs a Chromium browser.

## Send it in

[Set up commit signing](https://docs.github.com/en/authentication/managing-commit-signature-verification/about-commit-signature-verification)
with your own SSH or GPG key before making your first commit.

- One topic in a pull request, against `main`, from a branch of its own. Sign the commits
  (`git commit -S`).
- Start the title with `feat:` for a new feature, `fix:` for a repair or `chore:` for upkeep.
  Name the change, for example `fix: keep the job ad open when you save a CV`. GitHub uses
  the title for the squash commit. Features and fixes go into the changelog.
- Say why, what changed, and what you checked. Add pictures of each page you changed, from
  `npm --prefix frontend run screenshots`.
- Write plain messages that make sense on their own.
- Update the guide or skill that describes what you changed.

Mark the pull request ready to start CI. It runs all checks, including the browser tests,
printing CVs and checking the installed wheel. The browser tests run in twelve parts with two
workers each. The checks do not run again after the merge.

## Release a version

After a feature or fix lands on `main`, release-please opens or updates a draft pull request.
It sets the version in the packages and lock files and writes [CHANGELOG.md](CHANGELOG.md).

1. Check the version and read the changelog. For a database change, check which versions
   people can upgrade from.
2. Mark the pull request ready for review, wait for the checks to pass, and squash it with
   its original title.
3. Check on GitHub that the release tag `vX.Y.Z` and `stable` point to the same commit.
   People get the new version when `stable` moves.
4. If the tag and `stable` point to different commits, update `stable` by hand because a rerun
   skips the update. Fetch the newest release tag with `git fetch origin tag vX.Y.Z` and run
   `git push origin 'vX.Y.Z^{commit}:refs/heads/stable'`. Then check both refs again.

After a release its database layout is fixed. A later change needs a new schema number and an
upgrade ([database rules](.claude/rules/database.md)). The changelog names the versions from which
people can upgrade.

## License

chai has the [MIT license](LICENSE), and so has what you contribute.
