---
paths:
  - "frontend/**"
---

# The dashboard

Before you work on a page, a sheet, a message or a picture, read
[SOUL.md](design/SOUL.md) and use each object only for the meaning in its table.
Before you hand it over, ask the five questions of the tea house test.

## Where things are

- `src/shell/` is the frame: header, search, addresses. `src/shell/areas/<area>.ts` lists the
  pages of `street`, `jobs`, `desk`, `profile` and `settings`.
- `src/screens/` holds the pages. A page is the default export of its module, takes no props
  and draws one `Main` with one `h1`. If its address does not name it fully, it calls
  `useTitle`.
- `src/ui/` holds the parts every page is built from. `npm --prefix frontend run dev`, then
  `/parts.html`, shows them all, also with long names, while busy, refused and offline.
  Use them as they are. If a part is not enough, change it there, for every page.
- `src/query/` reads and writes through the client in `src/api/`, whose types come from the
  server. Write with `useApiMutation`. For a record with a version, check `isConflict`: when
  it changed elsewhere, the person keeps what they typed, and the page says so.
- A device signed in with a code may do less (`DEVICE` in `scopes.py`). A button or menu item for
  what it may not do gets `atComputer` and is left out there. A whole part says `AT_COMPUTER`
  once (`devices.spec.ts`).

The dashboard has no rules of its own about the data. If it needs one, the server gets it.

## Look

- Colors, line widths and fonts come from `src/ui/tokens.css`. Every page works in light and
  dark. `contrast.test.mjs` and `ui.test.mjs` check colors and contrast.
- Square corners, ink lines, no blur and no soft shadow. Only what floats has a hard edge under
  it. Text has at least 16 px, in four weights.
- Styles are in the layer `ui` or `screens`. Widths are container queries. Every page
  fits from 360 px on without scrolling sideways, and a control on a phone is at least
  44 px high and wide (`shell.spec.ts`, `targets.spec.ts`).
- In a wide window a page stays in the middle, at most as wide as `--wide`, and only
  backgrounds, the street and the city reach the edges. A line of text ends at about 75
  characters (`shell.spec.ts`).
- A page that asks one thing or leads through a few steps is one sheet with the class
  `window` (`src/ui/frame.css`), in the middle of the blue wall, or of the snow in the first
  steps. With two columns it is `window wide`.
- A sheet ends where its content ends. What has to stay in sight beside something longer
  has the class `stays`: it scrolls by itself.
- One main button in a panel. Lines and columns come before boxes.
- A status always has its word (only light or dark is a sun or a moon alone, and in a small
  window the teapot opens its words). Color and pictures alone say nothing to many people.
- Everything works by keyboard, focus stays visible, and no page has a serious finding against
  WCAG 2.2 AA (`accessibility.spec.ts`).
- `npm --prefix frontend run budget` limits the size of scripts, styles, fonts and pictures. Do
  not raise a limit to make a change fit.

## What the pictures mean

A picture is used for its one meaning only, so that people can trust what they see.

| Picture | Meaning |
|---|---|
| A building on the street | One application |
| Lamp over the door | Ready, only sending is left |
| Lit windows | An employer has the papers. The more light, the further it is |
| Open door | An interview or more |
| Green flag | An offer, or the job was taken |
| Shutters | Closed, for whatever reason |
| Chai house | Home |
| Stamp | Records what happened. It sends nothing |
| Red ring | The person chose this job |
| Yellow sheet | Needs the person now. At most one on a page |
| Sun or moon | chai is light or dark now. A press switches |
| Double teapot in the header | It boils while an agent works. How full it is shows what is left of the AI plan |

If no picture fits, build it plain. Settings, lists, errors and dialogs have none.

The kit `scripts/art/pixelkit.py` draws the pictures in `public/assets/art/`. Change the
kit, never a PNG, and run `uv run python scripts/art/check_art.py`.

What moves by itself stops while somebody types, while a dialog or the sheet of the teapot is
open, when the computer asks for less motion and when the person chose "Still". Nothing
important may show only as movement.

## How a page behaves

- Say in the first line where the person is, and make the next step obvious.
- Prefer Undo to a question. Ask only before something is lost for good, and name what goes and
  what stays.
- Keep what was typed when a dialog closes or a request fails.
- An empty page says what belongs there. An error says what happened and what helps, next to
  its cause.
- An agent's answer about a job is a word with its reason and the harness or key name, never
  a score: it looks more certain than it is. "4 of 6 points" counts the points of the ad
  that are met and is the only number. The number of hidden jobs stays in sight.
- Never rank, score or cheer the person, and count no failures.
- Show an ad, a CV or a letter as it was written, with its language in `lang`.

Add a new page or state to `frontend/tests/areas/<area>.ts`. The checks of every page and the
screenshots read that list.
