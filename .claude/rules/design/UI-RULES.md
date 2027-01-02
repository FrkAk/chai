---
paths:
  - "frontend/src/**"
---

# Interface rules

The pixel art has the personality. The interface around it is plain, sharp and quick. Values live in `tokens.css`; use the variables, not raw hex.

## Type

| Use | Font | Size |
|---|---|---|
| Page and panel headings, name signs, stamp marks | Jersey 15, weight 400 only | 24px and up |
| Everything else | Schibsted Grotesk 400, 500, 700, 800 | 16px and up |

- Keep Jersey 15 for headings, including group headings in tables, name signs and stamp marks. Use Schibsted Grotesk for sentences, forms and buttons. Printed CVs use Liberation Sans, Arial or Helvetica.
- Job titles in ads use Schibsted Grotesk 800 with tight spacing: they are printed matter.
- Sentence case everywhere. No all-caps labels, no small gray headings above headings.
- Both fonts ship in `fonts/`. Nothing loads from the web. They cover English, German, Turkish and most other languages in Latin letters. Other scripts fall back to the system font, which is fine in ads and CVs.

## Shape

- **Square corners.** Radius is always 0.
- **Ink lines, no soft shadows.** 3 to 4px round a panel, 2px round a control, 1px between rows. Only what floats (menu, dialog, slip) has a hard step under it, `--step`.
- Use `--dusk` or `--page` for the background, `--paper` for sheets and buttons, `--field` where you type, `--lift` for menus and dialogs, and `--lamp` for what is picked.
- **Nothing covers half a picture or half a sign.** Pictures in the wallpaper stand only at the foot, where nothing lies on them.
- Use flat colors for surfaces. No glass, glow or blur.
- Lines and columns before boxes. Do not wrap each item in its own card. A box means "a separate sheet of paper".
- Space in steps of 4: 8, 12, 16, 24, 32, 40.

## Color

| Token | Job |
|---|---|
| `--ink` | Text, lines and the primary button |
| `--bar` | Header and slips |
| `--paper` | Most of every working screen |
| `--lamp` | The current place, the selected thing |
| `--note` | The pale yellow sheet: what needs you now. One per screen |
| `--sky` | Title bars and side panels |
| `--page` | Behind everything on pages without a desk. Never pure white, so sheets and fields stand out |
| `--field` | Where you type. In dark it is deeper than the sheet |
| `--lift`, `--step` | Menus and dialogs, and the hard edge under them |
| `--dusk` | The desk under the papers. Always with its wallpaper, `--wall` |
| `--pen-tip` | The red pen on “Circle it” |
| `--match` | Green line under covered skills. Never for text |
| `--st-applied` `--st-interview` `--st-offer` `--st-closed` | Status text and stamps |

Text and status colors pass 4.5:1 on `--page`, `--paper`, `--field`, `--lift` and `--note`. On `--sky` only `--ink` and `--ink-soft` do. Check any new pair. Never let color be the only signal: status always has its word.

## Parts

Use the parts in `frontend/src/ui/`. Run `npm --prefix frontend run dev` and open `/parts.html` to see them.

- **Line under the header:** only for something the person must know or do now.
- **Header:** the wordmark at 3x, Street, Desk, Jobs, Profile and Settings, the save location, the teapot when available, Search, Add a job and the light switch. Counts show what needs attention. Allow a second row for larger letters. The header is at least 64px high on a wide screen and 60px on a phone. Below 870px, switch the look in Settings or Search. The header and its lines stay at the top while the page scrolls, except in a window under 800px wide or 500px high. What sticks below them adds `--stuck`.
- **Dock:** below 800px the places move to the foot of the screen and Settings becomes More. Each picture stands above its word. The count sits on the picture. The current place has a yellow picture, a yellow word and a 4px yellow line above it. Leave room below the 68px dock for the home line of the phone.
- **Button:** at least 44px high, square, with a 2px ink line. The main button uses `--paper` text on `--ink`, one per panel. Other buttons use ink on paper. Labels are verbs.
- **Text button:** bold and underlined, for navigation-like actions. Still 44px high.
- **Status mark:** the word in a 3px box in its status color, turned 1 to 2 degrees, like a small stamp. "Not finished" and "Closed" are plain words in the application list. "Ready to send" has its own small lamp, `.ch-lamp`.
- **Stamp:** four buttons at the foot of the building card on the desk, at least 48px high. Keep “Open their site” and “Stamp ‘Applied’” separate. A stamp records what happened and changes the building. It sends nothing.
- **Verdict:** `.ch-verdict`. A word with its own shape, then the reason. Never without the reason.
- **Marks in an ad:** underline a match with a solid line, a partial match with dashes, a missing match with a double line and an unknown with dots.
- **Desk order:** the application on the left, the paper in the middle, help on the right. Give the paper the most room.
- **Table:** a real table with a 3px ink line under the headings and 1px lines between rows.
- **Forms:** keep the label visible. Text fields have a 2px ink line and are at least 46px high.
- **Focus:** a 4px outline, `--focus`: ink on light, lamp on dark. On the header, the desk and the street it is lamp, on a lamp-yellow row ink. Red stays for trouble. Never removed.

## States every screen needs

| State | Rule |
|---|---|
| Empty | Say what goes here and give one action. On the street: tea house, one empty plot, the person |
| Loading | Keep the layout still. Say what is happening, how long it takes and how to stop or leave a long task. No shimmer |
| Error | What happened and how to fix it, next to the cause. Keep the rest of the page in place. Ink text on paper, no red panel, no jokes |
| Too much | Street scrolls sideways; tables page or scroll. Long names cut off with the full name available |
| Saving | Keep the button in place and ignore a second press while it is busy |
| Offline | Show a line under the header and disable changes while offline |
| Drafts | Keep what the person typed when they go back, close a form or cannot save |
| Undo | Offer Undo for stamps, circling and putting aside. Ask before a permanent loss and name what goes and what stays |

## Motion

Controls and paper move only in answer to something the person did. No fade-ins on load, no scroll effects. Respect reduced motion.

The pictures live a little by themselves: steam, snow, a flag, a tram, the cats. `MOTION.md` says where, how often and when they stop.

## Windows of any size

Use container queries on `.ch-app` in `frontend/src/ui/narrow.css`. Keep the work centered up to `--wide`.

- **Under 1100px:** stack columns unless the page sets `--narrow`. Job ads use two columns.
- **Under 700px:** the phone form. One column, slips fill the screen, tables become rows with their action at the top right. The one or two actions that matter stay above the dock (`.thumb`).
- **The street** shows at 2x on a phone, without name signs. Names and facts are in the list below it.
- Text must survive 200% zoom.

## Dark

Add `data-theme="dark"` to `<html>`. The tokens do the rest, so never write a raw color. The papers go dark, the lamp stays the lamp, and a finished CV stays white because it is a picture of paper.

## Any job market

The interface is in English. What people work on is not always: someone may apply in Germany, Turkey, Britain or anywhere else, often in several places at once.

- **Never translate, correct or restyle** an ad, a CV or a letter unless the person asks. Show it as written.
- Chai proposes the language of each CV, and the person can change it.
- Keep pay in the currency and period of the ad, such as “€58.000 brutto/Jahr”.
- **Customs differ:** photo, date of birth, length, signature and attachments vary by country. Keep what the person has. Do not add or remove these unasked, and do not state a country's custom as a rule.
- The app’s own dates read “9 January”, so nobody confuses day and month.
- Mark up foreign text with its language (`lang="de"`) so it is read aloud and hyphenated properly.
- Allow long words and long titles. Test with *Werkstudent Qualitätssicherung und Prüfstandsautomatisierung (m/w/d), Straßenbahn GmbH* and *İş Geliştirme Uzmanı, Çağrı Şirketi*.

## Keyboard and screen readers

- Everything works by keyboard, in reading order. Give each building button an accessible name with the company and the application’s status.
- The pictures are decorative to a screen reader. Keep the facts in words.
- "List only" remembers the choice.

## Signs you have drifted

Rounded cards, soft shadows, a gradient, an icon font, emoji, a percentage score, a chart nobody asked for, three equal boxes in a row, a purple anything that is not the office building, body text in the pixel font, "Welcome back!", or a second yellow panel. Remove it and go back to `SOUL.md`.
