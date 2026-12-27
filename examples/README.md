# Examples

Files to try chai with. The engineer in them, the employers and all facts are
invented. A running chai also gives out each file at `/api/v1/examples/{name}`.

| File | Contains | Try it |
|---|---|---|
| `career.json` | A career record | Send it as the body of `POST /api/v1/career/import` with a key that may do Everything |
| `preferences.json` | What the engineer looks for and rules out, facts, writing rules, and rules for agents | Send the items of a section to `PUT /api/v1/preferences/{section}`, and `settings` to `PATCH /api/v1/settings`, each with its `expected_version` |
| `cv.tex`, `letter.tex` | A one-page CV and a letter in LaTeX | In chai under **Profile**, **How my papers look**: start from the example |
| [`operator-workspace/`](operator-workspace/README.md) | A folder from which an agent works in chai, also on a schedule | Copy it and follow its README |
