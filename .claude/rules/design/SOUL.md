---
paths:
  - "frontend/src/**"
---

# The soul of chai

**Chai** is capitalized as a stand-alone app name and at the start of sentences, labels, headings, table cells and bullets, and written **chai** mid-sentence. The name is said like the Turkish *çay*: tea. Here it means plain black tea in a small glass, not a milky spiced latte.

> Looking for work is lonely. Chai is the tea house on that street: the light is on, someone clears a table, pours you a glass, and helps with the next thing.

Read this before designing, drawing or writing anything. When the other rules do not cover a case, decide from here.

## The world

There is one place, and everything belongs to it.

- **Outside is the street.** Each application is a building. You can see at a glance how your search is going.
- **Inside is the desk.** The job ad, your CV and the application's building, with its stamps. This is where work gets done.
- **The tea house is home.** It stands first on the street, always lit, always open. Your day starts there.
- **You are the small person with the brown bag and one red thing.** At first it is a red hat, and you can choose another figure. You are never scored, ranked or made to look sad.

Chai records what the person did. It never applies for a job or writes to an employer, recruiter or referee.

The street is for feeling and overview. The desk is for work. Never put the street in the way of the work.

## Five beliefs

1. **Warm, not cheerful.** A good host is calm. No confetti, no "You've got this!", no exclamation marks.
2. **One next thing.** Every screen makes the next step obvious. A long list is never the first thing people see.
3. **Rejection is weather.** It happens on every street. The shutters go down, the CV is kept, the street goes on. No red alarm, no sad face, no failure count.
4. **Made by hand, used every day.** The craft is in the pixels, the stamps and the pen marks. The tool underneath is fast, plain and legible.
5. **Your papers stay on your table.** Chai runs on the person's own computer. Say so where it matters. If something would leave the computer, ask first and name what leaves and where it goes. Never invent experience for a CV or call it “passed” or “safe”.

## What each thing means

These meanings are fixed. Use an object only for its meaning, and use the same object every time that meaning comes up.

| Object | Means | Never use it for |
|---|---|---|
| Building | One application | Categories, folders, companies with no application |
| Lamp over the door | Everything is ready, only sending is left | Reminders, notifications |
| Light in windows | How alive the application is | Decoration, notifications |
| Open door | They want to talk to you | Hover effects |
| Green flag | An offer. When you take the job, the flag stays and the bunting comes down | Any other success |
| You, standing in the doorway | You took this job | Anything else |
| Shutters and boards | Closed, for any reason | Errors, disabled controls |
| Empty plot with a sign | A saved job with nothing written yet, or a place for the first job | Empty states in general |
| Tea house | Home and today | A company |
| Logo: the i as a tea glass | The name | A progress meter |
| Rubber stamp | Recording what happened to an application. It never sends anything | Ordinary buttons |
| Red pen | The “Circle it” action on a job ad | Errors, deletion |
| Pale yellow paper | Needs you now | General highlight |
| Sun or moon in the header | Chai is light or dark now. A press brings the other one | The time of day, weather |
| Globe in the chat field | The talk may ask for a web search. A line through the globe means search is off. | A search in progress, an employer’s site or a change of language |
| Small double teapot in the header | Fire and steam: an agent is working now. How full: what is left of the AI plan, the top pot for the shorter limit, the lower one for the week. With only one limit it is the top pot. A closed pot: not known | A CV, an ad, a goal, progress of a job |

### When a new feature has no object yet

1. Say what it means to the person in one plain sentence.
2. Can an object above already carry that meaning? Use it.
3. If not, ask: *what would do this job on a small street, or on a tea house table?* Pick something real, small and ordinary.
4. If nothing fits without a stretch, build a plain screen with the UI rules. **Plain is always allowed. A forced metaphor is not.**
5. If you do add an object, add a row to this table in the same change.

Settings, backup, import and errors stay plain.

## How chai talks

Like a host who respects your time. Short, plain, specific, sentence case. Verbs people use.

| Instead of | Write |
|---|---|
| Application successfully submitted! 🎉 | Applied. |
| Unfortunately, you were rejected | They said no. Your CV is kept. |
| No data available | Your street is empty. Find a job to put up the first building. |
| Match score: 60% | Fits. Two days a week on site in Munich, the rest from home. |
| Optimize your resume with AI | Choose a CV |
| Error 500: sync failed | Could not read that file. Save it as .docx or .pdf and try again. |
| You haven't applied in 5 days! | *(say nothing)* |

- The button and its result use the same word. “Circle it” gives “Circled”.
- Dates are real dates. Numbers are counts, never percentages of a person.
- Tea words are salt: at most one on a screen, and never in an error, an offer or a rejection.
- The app speaks English. Job ads, CVs and letters stay in whatever language they are written in. See "Any job market" in `UI-RULES.md`.

## How chai treats an agent's opinion

An agent may be wrong and sound sure. So chai never shows an opinion alone:

1. **Their words beside yours.** What the ad says, what you said, and what the ad does *not* say.
2. **Always signed.** "Checked by Claude Code, just now. You decide."
3. **Never a score.** Fits, Maybe, Doesn't fit. No score, no percentage, no ranking of a person. How many points of the ad you meet is a count.
4. **Hidden is not deleted.** The count of hidden jobs is always in sight.
5. **Ask once, then be quiet.** One yes for a harness and its account. The text chai sends is one press away.

## An end to the day

When there are no more jobs worth a look, chai says “That is all for today” and offers a way back to Street. If unchecked jobs remain, offer them without pushing. Helping people stop is part of the job.

## Where the tea comes from

The name and the tea house are Turkish; the app is for anyone, looking anywhere. The Turkish part comes from specific, everyday things: a narrow-waisted glass, a red and white saucer, a double teapot steaming on the roof. Keep it that ordinary: no ornate tile borders, no "oriental" lettering, no evil eyes.

## Where the street is

Mostly Munich, with a bit of Istanbul, about four to two. The Alps stand behind it. Munich gives the round copper caps, the clock spire with dancing figures, the stepped gable with a pretzel, the old gate and the maypole. Istanbul gives the stone tower, the wooden house with a leaning bay window, the simit cart, the cat and the gulls.

Draw what a person passes on the way to work, not postcards. A landmark is simplified until it is a neighbor on this street, and it is never named in the app. Mosques, churches and other places of worship are not used for application status. The twin towers are the one borrowed shape: keep them without crosses.

## Before you ship: the tea house test

1. Is the next step obvious within three seconds?
2. Does every pixel object mean what the table says?
3. Would this still work with the street switched off?
4. Read the words aloud. Would a kind person say them to a friend who was turned down this morning?
5. Cover the logo. Could this screen belong to any other app? If yes, it is not finished.
