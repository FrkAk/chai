---
paths:
  - "scripts/art/**"
  - "frontend/public/assets/art/**"
  - "frontend/src/ui/art.ts"
  - "frontend/src/ui/street.css"
  - "frontend/src/screens/street/spots.ts"
---

# Pixel art rules

Draw the pixel art in `scripts/art/pixelkit.py`. Do not paint PNGs by hand, use an image generator, or bring in sprites from elsewhere.

```bash
uv run python scripts/art/pixelkit.py   # redraws frontend/public/assets/art/
uv run python scripts/art/banner.py     # then joins the moving pictures of the README from it
uv run python scripts/art/check_art.py  # checks these rules, and that every picture is what the kit draws
```

## The grid

- Draw at native size. Show at a whole-number scale: **4x** on the street, **2x** on a phone. Never 2.5x, never rotated, never blurred.
- One pixel size per picture. Do not place 4x art over 2x art in the same scene.
- CSS: `image-rendering: pixelated`.
- A building sprite is **60 x 104**. The building stands on row 85; pavement starts at row 86. Light from a door may spill 3 rows onto the pavement. Nothing else goes lower.
- Pixels are fully on or fully off. No soft edges, no gradients. Use the checkerboard dither only in the sky.

## How things are drawn

- **Front view, flat.** No perspective, no isometric, no 3D shading.
- **Ink outline, 1 pixel, `#1B2A41`** round every solid thing. Never pure black.
- **Light comes from the left:** a 2-pixel lighter edge on the left of each wall.
- **Three tones per wall:** base, light edge, brick shadow. Brick is a few short dashes, not a full grid.
- **Snow** sits on flat roofs with uneven drips.
- **One landmark per building.** You should know it by silhouette alone: twin copper caps, clock spire, pretzel gable, gate tower, cone-roofed tower, bay window, lighthouse, wind turbine, bottle kiln, clock tower, gable wheel, flat snowy roof, observatory dome. One is enough.
- **Striped awnings start and end in the same color**, so they always have an odd number of stripes. Use `awning()`, which checks this. An even number looks unfinished.
- **Steam** means hot tea or a working kiln. Small steam is drawn with `curl()`, on yellow with a darker edge so it shows.
- Shapes are chunky. If a detail needs more than about 12 pixels to explain itself, leave it out.

## Color

Use only the colors named at the top of `pixelkit.py`. Pick a wall ramp from `RAMP`; do not mix new hues.

- **Yellow `#FFD84D` is light.** Reserve the brightest yellow on buildings for signs of progress, such as a lit window or bunting. The tea house is always lit.
- **Dawn and closed versions are computed** by `dawn()` and `close_down()`. Never choose those colors yourself.
- Tea red `#A8321A` belongs to tea.

## The status language

The shape changes as well as the color, so it works for people who cannot tell the colors apart.

| State | Windows | Door | Extra |
|---|---|---|---|
| draft | all dark | shut | |
| ready | all dark | shut, **lamp lit above it** | nothing else. The light grows from here |
| applied | first one lit | shut | a kiln smokes, a lighthouse lamp comes on |
| interview | all lit | open, light on the pavement | |
| offer | all lit | open | green flag and bunting |
| accepted | all lit | open, the small person stands in it | flag stays, bunting is gone |
| closed | shuttered | boarded, snow on the step | color drained |

`plot-saved` marks a saved job with no work on it yet, or the place for the first job. `teahouse-open` has no states.

## Adding a building

`observatory` is the worked example. Copy its shape:

```python
def observatory(x, s):
  c, hi, b, dr = RAMP['leaf']                 # 1. choose a ramp
  box(x+1, 54, 44, 32, c, hi); brick(...)     # 2. the wall
  ...                                         # 3. ONE landmark on the roof
  snow(x+1, 54, 44)                           # 4. snow
  windows([(x+6, 62), (x+32, 62)], s)         # 5. at least two windows; they set the status
  door(x+18, is_open(s), dr, s == 'closed')   # 6. the door
  if s in ('offer', 'accepted'):
    bunting(x+1, 56, 44)
    flag(x+4, 33, 18)
```

1. Keep the building within `x` to `x+47` (snow and flags may reach 3 pixels past).
2. Always use `windows()` and `door()`, so status looks the same everywhere.
3. Add the name to the right set in `TYPES`, to `Building` in `backend/chai/models.py` and to `BUILDINGS` in `frontend/src/ui/art.ts`. Run the three commands above. Keep the cat positions in `frontend/src/screens/street/spots.ts` and door positions in `frontend/src/ui/street.css` in step with the manifest (`frontend/tests/art.test.mjs`).
4. Look at all seven states beside the existing buildings. It passes if the silhouette is new, the status is readable from across the room, and it does not look like the star of the street.

A building is a *place*, never a company's logo or real premises.

## Sets

`MUNICH`, `ISTANBUL` and `ANYWHERE` in `pixelkit.py` group the buildings. New applications use Munich and Istanbul first. Copper green (`PATINA`) is for old Munich roofs and clay (`TILE`) for pitched ones.

Small extras in `art/scene/`: gull, maypole, simit cart, tree, lamp. Two or three on screen at most, in the gaps between buildings, never over a door or window. They mean nothing and do nothing.

The cats are the ones to look for: at most three on the whole street, each time somewhere else. They walk over the pavement and along a roof, sit in a gap, look out of a window, lie on the frame above one, and stand small on the hills. A cat may pass a door but never rests in front of one. A cat covers no name, no lamp over a door, no flag, no bunting and not the person. No cat floats: `spots()` in the kit names the places on each building, and `check_buildings.py` looks at what is under the paws. The four coats are orange, grey, white and dark, never yellow.

## People

The person on the street is whoever sits at the computer. At first it is the figure with the red hat. `PEOPLE` in the kit has ten more to choose from, as mixed as the people of a city, all in the clothes of a working day.

- The tone of the face, the hair and the clothes tell them apart. A face is a plain field: never draw a feature of it, and never exaggerate.
- Each one has the brown bag and exactly one red thing: a tie, a scarf or a head scarf. No clothes are yellow.
- Names in the code and words on the screen say hair and clothes, and nothing else about the person.
- At night a face cools down less than the rest (`FACES`), so that each one can be seen. Look at all of them by day and at night, large and at real size.

## The logo

- `brand/wordmark-on-dark` and `wordmark-on-light`: c, h, a, and an i that is a hot glass of tea; the curl of steam is its dot. Native size 34 x 17; show at whole-number scales, 3x in the header.
- `brand/app-icon-*` shows the tea house window with a steaming glass. Use the square icon at whole multiples of its 32px grid.
- Keep clear space of 3 native pixels all round. Do not recolor, outline, tilt or animate it, and do not type the name in a font as a logo. In sentences, write chai.

## Icons and small art

- Build icons from squares in SVG with `shape-rendering="crispEdges"`, as in `frontend/src/ui/Icon.tsx`. Use at most three colors.
- No icon libraries and no emoji mixed in.
- Put icons beside their words. The sun or moon in the header and the globe in chat have a tooltip and a name for screen readers. Below 1240px the words of the teapot appear in its tooltip, its name and the sheet it opens.
- `pot/`: the double teapot of the header, 17 x 19, at 3x, and at 2x under 360px. The insides of both pots are open, and `levels.png` lies behind them. A pot nobody can look into is closed. There is no night version, because the header is always dark.

## Wallpaper

`pattern()` draws the dots, `foot()` and `frieze()` the border and the city, in one color that is one step from the wall. The four motifs are the glass, the tulip, the pretzel and the card. Do not add a fifth, and do not raise the contrast.

## Films

See [the motion rules](MOTION.md) for the four frames of a film and when it must stop.
