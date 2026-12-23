---
paths:
  - "scripts/art/**"
  - "frontend/public/assets/art/**"
  - "frontend/public/assets/look.js"
  - "frontend/src/ui/look.ts"
  - "frontend/src/ui/tokens.css"
  - "frontend/src/ui/frame.css"
  - "frontend/src/ui/float.css"
---

# Dark

**Every screen ships in light and dark together.**

## How it works

- `data-theme="dark"` on `<html>` changes the variables in the tokens. Nothing else is needed on a page.
- **Never write a color in a component.** If a color is not a variable, it will be wrong in one of the two.
- Under Settings, Password and look, choose **Like my device** (the default), Light or Dark. The browser keeps the choice.

`frontend/public/assets/look.js` sets the attribute before the first paint, so a dark page never flashes white. It is a file and not an inline script because the dashboard's Content-Security-Policy allows no inline scripts. It also follows the computer while the choice is "Like my device", and turns to light for printing. `frontend/src/ui/look.ts` reads and changes the choice.

## What changes and what does not

| Thing | In dark |
|---|---|
| Layers | The page is lighter than the wall, the sheet lighter than the page and the menu lighter than the sheet. Fields are deeper than their sheet |
| The desk | Its own wallpaper |
| Other pages | The city along the foot one step lighter |
| Yellow note | Dark amber, light text |
| Lamp yellow | **The same.** Ink text on it, as in light |
| Main button | Light with dark text |
| Checkboxes and radio buttons | Use `--tick`, ink in light and lamp yellow in dark |
| Status marks | Lighter versions of the same four colors |
| Pen icon and match line | The pen tip stays red. The match line gets lighter |
| Slip | Gets a light edge, because the page behind it is dark too |
| **The street** | By the clock, use dawn in dark. In light, use dawn until 9:00 and from 17:00. An explicit choice of Day or Dawn takes precedence |
| Snow under the first steps | Night snow |
| **CV and letter previews** | **Stay white.** They show the PDF as the employer sees it |
| Printing | Always light |

## Check both looks

Check each screen at 1440 and 390 px in both looks.

- text, and hints in empty fields, at least 4.5 to 1
- edges of buttons and fields at least 3 to 1
- in dark, at least 1.18 to 1 between the layers in `frontend/tests/contrast.test.mjs`
- on a phone, touch targets at least 44 px wide and high
