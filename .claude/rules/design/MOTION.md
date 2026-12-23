---
paths:
  - "scripts/art/**"
  - "frontend/public/assets/art/**"
  - "frontend/src/ui/life.css"
  - "frontend/src/ui/frame.css"
  - "frontend/src/screens/desk/desk.css"
  - "frontend/src/ui/tokens.css"
  - "frontend/src/screens/street/*.css"
---

# Wallpaper and life

**The street lives, the desk breathes, the paper stays still.** The closer something is to what a person reads or types, the less it moves.

All of it is drawn by `scripts/art/pixelkit.py`.

## Wallpaper

| Where | What | Class |
|---|---|---|
| Desk | Blue wall with small dots. Along the foot a row of glasses, tulips, pretzels and cards, and the city under it | `.ch-main.desk` |
| Other pages | Only the city along the foot, very pale | `.ch-main` |
| Street | None. The street is the picture | `.str` followed by `.ch-main` |
| First visit, sign in, first steps | Untouched snow under the street | `.ch-main.snow` |

- The wallpaper is **one step** lighter or darker than the wall. If you notice it before the papers, it is too strong.
- **Nothing is cut.** The dots are too small to be cut by a paper. The pictures stand only at the foot, and the desk keeps 256px free for them (128px on a phone), other pages 176px (88px). On a phone with fixed actions at the bottom, leave out the city.
- Behind the cat and the tea there are only dots.
- Never on a sheet, a note, a table or a dialog. Those are paper.
- One pattern for the whole app. No pattern per page, no season sets, no pictures to choose from.
- Dark has its own files. The variables in `tokens.css` swap them.

## What moves by itself

| Where | What | How often |
|---|---|---|
| Street | Steam from the tea house, slow snow | always |
| Street | The flag of an offer or of a job you took | always |
| Street | Kiln smoke, wind turbine, lighthouse lamp | while applied, interviewing, offered or accepted |
| Street | The blue Munich tram, the red Istanbul tram | each once a minute, half a minute apart |
| Street | A gull | every 70 seconds |
| Street | Long names slide across their signs | until the pointer or keyboard focus rests on the building |
| Street | At most three cats: one comes, walks, rests and goes | rests for 10 to 30 seconds, and is away as long. With "Still" they rest at their places |
| Desk | Steam from a small glass | always |
| Desk | The cat: tail, blink, tail | 2 seconds, then 10 seconds of nothing |
| Waiting for the agent | A spoon goes round in the glass. It is not a progress bar | while waiting |
| Header | The teapot boils. Where a tea word appears beside it, the word changes once a minute | while an agent works. Jobs that only wait and stale answers light no fire |

Buildings stay still while unfinished, ready to send or closed. `frontend/public/assets/art/manifest.json` lists the buildings that move under `motion.moves`.

Nothing moves on Jobs, Profile, Settings, in a dialog, or on a sheet of paper, apart from the spoon and the teapot in the header.

## What moves because of the person

- Pick a building: the person walks there, at most 1.2 seconds. The card changes at once and never waits for the walk.
- A button moves down 2px when pressed.
- When a status changes, the picture changes at once. No fireworks, no confetti.

## When it all stops

The pause rules are in `frontend/src/ui/life.css`.

1. While a text field or select has focus.
2. While a dialog or the sheet of the teapot is open.
3. When the computer asks for less motion. This always wins.
4. When the person chooses **Still** in Settings, Password and look, "Moving pictures". `look.js` sets `data-motion="still"` on `<html>`, and the choice is kept in this browser. This is not optional: anything that moves by itself for more than 5 seconds needs a way to stop it (WCAG 2.2.2).
5. Leave background tabs to the browser. Use CSS animations instead of timers. The cats and the words beside the teapot follow their animations.

Still shows the first frame. A pause keeps the current frame. No meaning may depend on movement.

## How it is made

- A film is a PNG with **4 frames side by side**. For buildings and the tea house, frame 1 matches the still picture. `scripts/art/check_art.py` checks this.
- No GIF or video in the app: a GIF cannot be stopped.
- Put it in a `.reel`:

```html
<span class="reel" aria-hidden="true"><img src="/assets/art/motion/teahouse-open-dawn.png" alt=""></span>
```

- Use `steps()` for pixel pictures. Long names on signs scroll at a steady speed.
- Move the films with `transform`.
- Hidden from screen readers, never clickable. The cats do nothing.
- A long street scrolls inside `.walkway`. Snow and trams sit beside it, not in it, so they stay in place.

## Adding something that moves

First ask what it tells the person. If the answer is nothing, it may only live on the street. In `pixelkit.py`, use `FRAME` (0 to 3) in the drawing function, call `film()`, and look at it for a full minute. If it pulls your eye away from the work, slow it down or leave it out.
