# Unseen postings

Invented job postings the reading rules were not written against, held against five plans.
They measure how the rules, or an agent's verdicts, do on new wording. Software and related
roles come first, in German and English, for jobs in Germany; the rest are cooks and primary
teachers.

Whoever wrote these texts had read a description of the first reading rules with a few
examples, but not the readers or their phrase tables.

**Never tune rules or prompts to these postings.** Do not copy their words into a rule, a phrase
table, a prompt or another test, and do not change a label because a rule or an agent misses it.
A miss is a number in the report. When a rule needs an example, write a new one elsewhere. A
label changes only when it is wrong by the posting's own text, and the commit says why.

## Format

- `plans.json` holds each plan's criteria, `postings/<plan>/<n>-<slug>.json` its postings, in
  the format of `corpus_fixtures.py`. A posting's `persona` is its plan. The plans have no
  career behind them, so `auto_prepare` is false and `cv` null.
- `evidence` lists every fact a posting states, so a fact read beyond it counts as wrong. Only
  `place` is not exhaustive: a text may name other places than the workplace.
- What a posting leaves out has no label, and its criterion is `unknown`. Nothing is inferred
  but the country: 40 hours a week alone is no full-time label, and an unnamed level no seniority.
- `country` follows from the town of the workplace, also where the text does not name it.
- `negated` means the text rules the fact out ("German is not required"). "An advantage, but no
  requirement" is optional: a language named so is labeled like a required one, not negated. A
  level the text does not name is null.
- A school-leaving certificate is no `qualification`, and a customer's site is no `work_mode`.
- The format has no field for travel, office days or daily rates, so these carry no label.

## Report

`test_unseen_postings.py` fails on an invalid label and never on a miss. It prints the counts. A
labeled fact is found, missing, or deferred when chai cannot read that kind of fact yet; one
read with another value counts as both missing and wrong.

    uv run pytest -n 0 backend/tests/jobs/test_unseen_postings.py -k report
