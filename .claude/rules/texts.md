---
paths:
  - "**/*.md"
  - "frontend/src/**"
  - "backend/chai/**/*.py"
---

# Texts

Many readers look for work, are tired, and did not learn this trade. They need the fact and the
next step.

## Language

- Code, API, dashboard, skills and guides are in American English. The dashboard has no second
  language (`shell.spec.ts`).
- Ads, CVs, letters and what a person wrote keep their own language. chai never translates or
  corrects them unasked. Chai proposes the language of each CV, and the
  person can change it.
- Dates have the month as a word ("9 January"), so nobody mixes up day and month. Pay stays in
  the currency and period of the ad.

## How to write

- Use Chai at the start of sentences, labels, headings, table cells and bullets and as the stand-alone app name. Use chai mid-sentence.

- Short, common words. One word for one thing, on the screen, in the guides and in the skills.
  Buttons are verbs, and the result uses the same verb.
- Say what happened and what helps: "Could not read that file. Save it as .docx or .pdf and try
  again."
- No praise of chai, no exclamation marks, no emoji, no cheering. An error or a rejection is no
  place for a joke.
- "Always", "never" and "every" only where a test proves it.
- Say what is sent, to whom, and what chai cannot do. Do not cut that to save space.
- A sentence that could stand in the guide of any other program says nothing. Put the fact
  there, or leave it out.

## Words on the screen

| Write | Not |
|---|---|
| Street, Desk, Jobs, Profile for the pages, "your street" and "your profile" in a sentence | My street, Find jobs, My CV, My profile |
| Job ad | Posting |
| Circle it | Shortlist |
| Put aside, take back | Dismiss, restore |
| Ready to send | Ready |
| They said no | Rejected |
| Checked, not checked | Verified, not verified |
| Harness for what you install and sign in to | AI program |
| Agent for what does the work. Name the product when known. | AI, agent or assistant with "your" before it |
| Model for what the agent runs on | Harness |
| Script for your own code that uses a key | Agent |
| AI for categories like "Without AI" | A product name |

The names in the code and the API still differ.

## Guides, skills and comments

- `backend/tests/test_docs.py` checks links and the routes and tools that a guide names,
  `backend/tests/assistant/test_skills.py` the size of each skill and the tools it names.
  A change in behavior changes the guide and the skill too.
- `docs/` holds the guides for people who use chai, and their pictures. What a developer must know
  stands in these rules or in `CONTRIBUTING.md`.
- The running server describes every operation at `/api/docs`. Guides do not repeat it.
- A comment, a test name or a commit message is clear to somebody who sees only that line:
  no abbreviations of a plan, no numbers without a link.
