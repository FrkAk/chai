"""chai pixel kit: the only way art is made for this app.

  uv run python scripts/art/pixelkit.py   redraws everything in frontend/public/assets/art/
  uv run python scripts/art/check_art.py  checks every sprite against the rules and this code

To add a building: write one function like the ones below, add its name to
TYPES, run both commands. Never paint a PNG by hand and never paste in
generated images: the code is what keeps every sprite in the same language.

Units are native pixels. The app shows art at 4x (or another whole number).
"""
import json
import math
import os
import random
from itertools import pairwise

from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'frontend', 'public', 'assets', 'art')
H, GROUND = 104, 86                       # sprite height, first row of pavement
STATES = ['draft', 'ready', 'applied', 'interview', 'offer', 'accepted', 'closed']
STATE = ''                                # the state being drawn, set by main()
TYPE = ''                                 # the building being drawn, set by main()
FRAME = 0                                 # the film frame being drawn, 0..3. Frame 0 is always the still picture
MUNICH = ['twintowers', 'townhall', 'bakery', 'citygate']
ISTANBUL = ['stonetower', 'bayhouse']
ANYWHERE = ['lighthouse', 'windworks', 'kiln', 'clocktower', 'gable', 'office', 'observatory']
TYPES = MUNICH + ISTANBUL + ANYWHERE     # new applications use the front of the list first

# Shared colors (day). Dawn and closed versions are computed, never picked.
INK, LIT, OFF, SNOW = '#1B2A41', '#FFD84D', '#4D6A8A', '#FFFFFF'
GLOW, WOOD, WOOD_D = '#FFE99A', '#C98149', '#8A4B22'
SHUT, SHUT_D, SNOW_D = '#7B8794', '#5C6875', '#D6EEF7'
RED, BLUE, GREEN, PAPER = '#E4483B', '#3C7DD9', '#2FA866', '#FFF0B8'
TEA, TEA_L, TIN, TIN_D = '#A8321A', '#D9622B', '#C9D3DC', '#8C9BAA'
PATINA, PATINA_L, PATINA_D = '#5FAF97', '#93D2BD', '#438873'   # old copper roofs
TILE, TILE_L, TILE_D = '#B4532E', '#D5744A', '#8F3B1C'           # clay roofs
# Cats: fur, stripes, eyes. None is yellow, because that is light
SLATE = '#33415A'
COAT = {'orange': ('#F08A4B', '#D06F33', INK), 'grey': (TIN_D, SHUT_D, INK), 'white': (SNOW, TIN, INK), 'dark': ('#46546E', SLATE, PATINA_L)}
# People: the tones of faces and hands, then hair with the side in the light. Clothes are never yellow either
FACE = ('#F4CFAE', '#E9BC8C', '#A8683F', '#754528')
HAIR = {'black': ('#3A2A2A', '#5A4644'), 'jet': ('#232A3C', '#4A5570'), 'brown': ('#6B4028', '#93603C'), 'red': (TILE, TILE_L), 'grey': (TIN_D, TIN)}
# Wall ramps: base, light edge, brick shadow, door
RAMP = {
  'sea':    ('#3C7DD9', '#6CA3EE', '#2B63B5', '#1D4F9C'),
  'copper': ('#F08A4B', '#FFB07E', '#D06F33', '#8C3F16'),
  'straw':  ('#E0B04A', '#F5CE75', '#C18F2C', '#2E7D6B'),
  'post':   ('#D8433B', '#F07068', '#B5322B', '#7A1F1A'),
  'teal':   ('#2E9C8F', '#5CC2B5', '#1F7F74', '#14544C'),
  'plum':   ('#7C6FB0', '#9D92CB', '#665A99', '#3D3466'),
  'leaf':   ('#5E9E4A', '#86BF70', '#467A37', '#2C4F22'),
  'brick':  ('#C46A48', '#E08F6C', '#A35236', '#5E2A1A'),
  'stone':  ('#CDBFA6', '#E8DDC8', '#AD9E84', '#5B4A35'),
  'butter': ('#F0CB6B', '#FBE3A0', '#D3AC48', '#2C4F22'),
  'rose':   ('#C9566B', '#E58494', '#A63F53', '#4F1A27'),
  'plaster':('#F2DFC0', '#FFF3DE', '#D9BF97', '#7A1F1A'),
}

def new(w, hh=H):
  global im, d
  im = Image.new('RGBA', (w, hh), (0, 0, 0, 0)); d = ImageDraw.Draw(im)

# ---------- primitives: build everything from these ----------
def r(x, y, w, h, c): d.rectangle([x, y, x+w-1, y+h-1], fill=c)
def box(x, y, w, h, c, hi):
  "Wall: 1px ink outline, flat fill, 2px light edge on the LEFT."
  r(x-1, y-1, w+2, h+1, INK); r(x, y, w, h, c); r(x, y, 2, h, hi)
def brick(x, y, w, h, c):
  "A few short dashes, never a full brick grid."
  rnd = random.Random(4)
  for j in range(y+3, y+h-2, 5):
    for i in range(x+4+(j % 2)*3, x+w-4, 9):
      if rnd.random() < .55: r(i, j, 3, 1, c)
def win(x, y, lit, shut=False, w=8, h=9):
  r(x-1, y-1, w+2, h+2, INK); r(x, y, w, h, LIT if lit else OFF)
  if shut:
    r(x, y, w, h, SHUT)
    for j in range(y+1, y+h, 2): r(x, j, w, 1, SHUT_D)
  else:
    r(x+w//2, y, 1, h, INK); r(x, y+h//2, w, 1, INK)
    if not lit: r(x+1, y+1, 2, 1, '#86A4C0')
  r(x-1, y+h+1, w+2, 1, SNOW)
DOORS = {}                                # the left edge of each door, for the manifest: there stands who took the job
def door(x, opened, c, shut=False):
  G = GROUND; DOORS[TYPE] = x
  if STATE == 'ready':                    # the lamp over the door: all done, only sending is left
    r(x+2, G-23, 6, 5, INK); r(x+3, G-22, 4, 3, LIT); r(x+1, G-16, 8, 1, GLOW)
  r(x-1, G-17, 12, 17, INK); r(x, G-16, 10, 16, LIT if opened else c)
  if opened: r(x-4, G-16, 4, 16, c); r(x-5, G-17, 1, 17, INK); r(x-2, G, 14, 2, LIT); r(x-1, G+2, 12, 1, GLOW)
  else: r(x+7, G-8, 1, 2, LIT)
  if STATE == 'accepted':                 # you took this job: you stand in the doorway
    r(x+2, G-14, 6, 2, RED); r(x+3, G-15, 2, 1, SNOW); r(x+2, G-12, 6, 4, INK); r(x+3, G-12, 4, 3, FACE[0]); r(x+1, G-8, 8, 5, INK); r(x+2, G-8, 6, 4, BLUE); r(x+2, G-3, 2, 3, INK); r(x+6, G-3, 2, 3, INK)
    if FRAME in (1, 3): r(x+8, G-12, 2, 5, INK); r(x+8, G-12, 1, 2, FACE[0])     # waves
  if shut: r(x-1, G-12, 12, 2, WOOD); r(x-1, G-7, 12, 2, WOOD); r(x-3, G-3, 16, 3, SNOW)
def snow(x, y, w):
  "Every flat roof gets this cap with uneven drips."
  r(x-2, y-3, w+4, 3, SNOW)
  for i in range(x-1, x+w, 5): r(i, y, 2, 1+(i % 3), SNOW)
def flag(x, y, n):
  r(x, y, 1, n, INK)
  for i in range(14):                     # one column at a time, so it can wave
    k = {1: -(i > 8), 2: -(4 < i < 10), 3: +(i > 8)}.get(FRAME, 0); r(x+1+i, y+k, 1, 9, GREEN)
    for a, b, h in ((4, 3, 3), (5, 5, 2), (6, 3, 3), (7, 2, 2)):
      if a == i: r(x+1+i, y+b+k, 1, h, SNOW)
def bunting(x, y, w):
  if STATE == 'accepted': return          # the party is over, the flag stays
  for i in range(w//6):
    c = (LIT, BLUE, SNOW, RED)[i % 4]; r(x+1+i*6, y, 4, 2, c); r(x+2+i*6, y+2, 2, 1, c)
def awning(x, y, widths, h):
  "Odd number of stripes, so it starts AND ends in red. White hangs one pixel lower."
  assert len(widths) % 2 == 1
  for i, w in enumerate(widths): r(x, y, w, h+i % 2, SNOW if i % 2 else RED); x += w
def steam(x, y):
  P = ((0, 9), (4, 5), (1, 0)); f = FRAME
  for (a, b), (a2, b2) in pairwise(P): r(x+a+(a2-a)*f//4, y+b+(b2-b)*f//4, 5, 3, SNOW)
  if f < 3: r(x+1+f, y-f, 5-2*f, 3-f, SNOW)                 # the top puff thins out
  if f > 1: r(x+1, y+14-f, f+1, f-1, SNOW)                  # and a new one starts
SPOTS = {}                                # where a cat can be on each building, for the manifest
def spots(kind, *where):
  """Where a cat can be, in columns and rows of the picture. scripts/art/check_buildings.py sees to it that none floats.
  roof: the row of the ledge, how far to the left and right a cat can walk there, and where it rests. It stands behind the picture.
  over: the left edge of a cat that lies above a window, and the row of the frame. window: the corner of a pane."""
  if TYPE: SPOTS.setdefault(TYPE, {})[kind] = [list(w) for w in where]
HILLS = []                                # where a small one stands in the gaps before the hills and on two of the Alps
def windows(panes, s):
  "The status language. draft: none lit. ready: lamp over the door. applied: one window. interview, offer, accepted: all. closed: shutters."
  spots('window', *panes)
  for n, (a, b) in enumerate(panes):
    win(a, b, is_open(s) or (s == 'applied' and n == 0), s == 'closed')
def is_open(s): return s in ('interview', 'offer', 'accepted')

# ---------- buildings: one landmark feature each, drawn for x = 6 ----------
def lighthouse(x, s):
  c, hi, _, dr = RAMP['sea']
  box(x, 52, 30, 34, c, hi); snow(x, 52, 30); windows([(x+4, 58), (x+18, 58)], s); door(x+10, is_open(s), dr, s == 'closed')
  box(x+33, 34, 12, 52, SNOW, SNOW)
  for j in (42, 58, 74): r(x+33, j, 12, 8, RED)
  r(x+31, 31, 16, 3, INK); r(x+33, 22, 12, 9, INK); r(x+34, 23, 10, 8, LIT if is_open(s) or s == 'applied' else OFF)
  if FRAME and (is_open(s) or s == 'applied'): r(x+31+FRAME*3, 23, 4, 8, GLOW)       # the lamp turns
  r(x+35, 18, 8, 4, RED); r(x+34, 17, 10, 1, SNOW)
  spots('roof', (49, 2, 22, 12))
  if s in ('offer', 'accepted'): bunting(x, 53, 30); flag(x+14, 34, 16)
def windworks(x, s):
  c, hi, b, dr = RAMP['copper']
  box(x+2, 44, 42, 42, c, hi); brick(x+2, 44, 42, 42, b); snow(x+2, 44, 42)
  windows([(x+8, 50), (x+19, 50), (x+31, 50), (x+8, 66), (x+33, 66)], s); door(x+19, is_open(s), dr, s == 'closed')
  r(x+33, 18, 2, 24, INK); r(x+33, 18, 1, 24, SNOW)
  tips = ((33, 6), (23, 24), (44, 24)) if not FRAME else [(33+round(12*math.sin(math.radians(q+FRAME*30))), 18-round(12*math.cos(math.radians(q+FRAME*30)))) for q in (0, 120, 240)]
  for a, e in tips: d.line([x+33, 18, x+a, e], fill=INK, width=2)
  r(x+32, 17, 3, 3, RED)
  spots('roof', (41, 4, 36, 14))
  if s in ('offer', 'accepted'): bunting(x+2, 62, 42); flag(x+10, 22, 20)
def kiln(x, s):
  c, hi, b, dr = RAMP['straw']
  box(x, 56, 46, 30, c, hi); brick(x, 56, 46, 30, b)
  for j in range(20, 56):
    w = int(5+11*(((j-20)/36)**1.5)); r(x+13-w, j, 2*w+2, 1, INK); r(x+14-w, j, 2*w, 1, '#B4532E'); r(x+14-w, j, 3, 1, '#D5744A')
  for j in range(25, 54, 5):
    w = int(5+11*(((j-20)/36)**1.5)); r(x+18-w, j, 3, 1, '#8F3B1C'); r(x+15, j+2, 3, 1, '#8F3B1C')
  r(x+8, 17, 12, 3, INK); r(x+9, 18, 10, 1, SNOW); snow(x, 56, 46)
  if s == 'applied' or is_open(s): steam(x+12, 4)
  windows([(x+4, 64), (x+34, 64)], s); door(x+19, is_open(s), dr, s == 'closed')
  spots('roof', (53, 20, 38, 37))
  if s in ('offer', 'accepted'): bunting(x, 58, 46); flag(x+36, 34, 20)
def clocktower(x, s):
  c, hi, _, dr = RAMP['post']
  box(x, 42, 46, 44, c, hi); r(x+13, 28, 20, 14, INK); r(x+14, 29, 18, 13, c)
  r(x+18, 31, 10, 9, SNOW); r(x+22, 32, 1, 4, INK); r(x+22, 35, 4, 1, INK); snow(x+13, 28, 20); snow(x, 42, 13); snow(x+33, 42, 13)
  windows([(x+4, 49), (x+19, 49), (x+34, 49), (x+4, 66), (x+34, 66)], s); door(x+18, is_open(s), dr, s == 'closed'); r(x, 60, 46, 1, INK)
  spots('roof', (25, 15, 25, 20), (39, 38, 38, 38))
  if s in ('offer', 'accepted'): bunting(x, 61, 46); flag(x+22, 9, 17)
def gable(x, s):
  c, hi, _, dr = RAMP['teal']; shut = s == 'closed'
  for j in range(18): r(x+17-j, 28+j, 2*j+12, 1, INK)
  for j in range(18): r(x+16-j, 27+j, 4, 2, SNOW); r(x+26+j, 27+j, 4, 2, SNOW)
  box(x+2, 46, 42, 40, c, hi)
  d.ellipse([x+15, 32, x+31, 48], fill=SNOW, outline=INK); d.line([x+23, 33, x+23, 47], fill=INK); d.line([x+16, 40, x+30, 40], fill=INK); r(x+22, 39, 3, 3, RED)
  windows([(x+7, 54), (x+31, 54)], s)
  r(x+5, 67, 13, 13, INK); r(x+6, 68, 11, 11, LIT if is_open(s) else SHUT_D if shut else OFF); w = INK if is_open(s) else SNOW
  if not shut: d.ellipse([x+7, 72, x+11, 76], outline=w); d.ellipse([x+12, 72, x+16, 76], outline=w)
  for i in range(5): r(x+3+i*3, 65, 3, 3, SNOW if i % 2 else RED)
  door(x+27, is_open(s), dr, shut)
  spots('roof', (28, 20, 20, 20))
  if s in ('offer', 'accepted'): bunting(x+2, 49, 42); flag(x+22, 8, 20)
def office(x, s):
  c, hi, b, dr = RAMP['plum']
  box(x, 40, 46, 46, c, hi); brick(x, 40, 46, 46, b); r(x-3, 33, 52, 7, SNOW); r(x+4, 30, 36, 3, SNOW)
  windows([(x+5, 48), (x+19, 48), (x+33, 48), (x+5, 65), (x+33, 65)], s); door(x+18, is_open(s), dr, s == 'closed')
  spots('roof', (30, 8, 30, 20)); spots('over', (9, 47), (23, 47), (37, 47))
  if s in ('offer', 'accepted'): bunting(x, 60, 46); flag(x+22, 10, 20)
def observatory(x, s):
  "Worked example for .claude/rules/design/ART-RULES.md: landmark = dome with a telescope slot."
  c, hi, b, dr = RAMP['leaf']
  box(x+1, 54, 44, 32, c, hi); brick(x+1, 54, 44, 32, b)
  for j in range(20):
    w = int(17*math.sqrt(1-((19-j)/20)**2))+1; r(x+22-w, 33+j, 2*w+2, 1, INK); r(x+23-w, 33+j, 2*w, 1, TIN); r(x+23-w, 33+j, 2, 1, SNOW)
  r(x+22, 34, 5, 19, INK); d.line([x+25, 42, x+34, 27], fill=INK, width=4); d.line([x+25, 42, x+33, 29], fill=TIN_D, width=1)
  snow(x+1, 54, 44)
  windows([(x+6, 62), (x+32, 62)], s); door(x+18, is_open(s), dr, s == 'closed')
  spots('roof', (51, 3, 37, 37))
  if s in ('offer', 'accepted'): bunting(x+1, 56, 44); flag(x+4, 33, 18)

# Munich
def twintowers(x, s):
  "Two brick towers with round copper caps."
  c, hi, b, dr = RAMP['brick']
  for j in range(14): r(x+14-j//3, 46+j, 18+2*(j//3), 1, TILE)
  r(x+14, 44, 18, 2, SNOW); box(x+15, 60, 16, 26, c, hi)
  for t in (x+1, x+31):
    box(t, 30, 14, 56, c, hi); brick(t, 62, 14, 24, b); r(t-1, 45, 16, 1, INK)
    for j, w in enumerate((1, 1, 2, 4, 6, 7, 8, 8, 8, 7)):
      y = 19+j; r(t+7-w-1, y, 2*w+2, 1, INK); r(t+7-w, y, 2*w, 1, PATINA); r(t+7-w, y, min(2, w), 1, PATINA_L)
    r(t+6, 14, 2, 5, INK); r(t+3, 22, 5, 1, SNOW); r(t+1, 29, 12, 1, SNOW)
    r(t+4, 34, 6, 6, SNOW); r(t+6, 35, 1, 3, INK); r(t+6, 37, 3, 1, INK)
  windows([(x+4, 49), (x+34, 49), (x+4, 67), (x+34, 67)], s); door(x+18, is_open(s), dr, s == 'closed')
  spots('roof', (44, 21, 21, 21)); spots('over', (7, 66), (37, 66))
  if s in ('offer', 'accepted'): bunting(x+15, 62, 16); flag(x+22, 8, 36)
def townhall(x, s):
  "A tall clock spire with a little balcony of dancing figures."
  c, hi, _, dr = RAMP['stone']
  box(x, 54, 46, 32, c, hi)
  for i in range(x, x+44, 8):
    if not x+12 < i < x+30: r(i, 48, 6, 6, INK); r(i+1, 49, 4, 6, c); r(i+2, 46, 2, 3, INK); r(i, 47, 6, 1, SNOW)
  box(x+15, 28, 16, 58, c, hi)
  for j in range(18): w = 1+j//2; r(x+22-w, 10+j, 2*w+2, 1, INK); r(x+23-w, 10+j, 2*w, 1, PATINA); r(x+23-w, 10+j, 1, 1, PATINA_L)
  r(x+14, 27, 18, 2, SNOW); r(x+19, 31, 8, 8, INK); r(x+20, 32, 6, 6, SNOW); r(x+22, 33, 1, 3, INK); r(x+22, 35, 3, 1, INK)
  r(x+16, 43, 14, 10, INK); r(x+17, 44, 12, 8, PAPER)
  for i, q in enumerate((RED, BLUE, GREEN)): r(x+18+i*4, 46, 2, 2, '#C98A5C'); r(x+18+i*4, 48, 2, 4, q)
  r(x+15, 53, 16, 2, WOOD_D)
  windows([(x+4, 58), (x+34, 58), (x+4, 72), (x+34, 72)], s); door(x+18, is_open(s), dr, s == 'closed')
  spots('roof', (49, 4, 4, 4), (49, 37, 37, 37))
  if s in ('offer', 'accepted'): bunting(x+15, 57, 18); flag(x, 26, 21)
def bakery(x, s):
  "A stepped gable with a pretzel."
  c, hi, _, dr = RAMP['butter']
  for k in range(5): r(x+2+k*4, 42-k*4, 42-k*8, 4, INK); r(x+3+k*4, 43-k*4, 40-k*8, 4, c); r(x+2+k*4, 41-k*4, 5, 2, SNOW); r(x+39-k*4, 41-k*4, 5, 2, SNOW)
  r(x+18, 24, 10, 2, SNOW); box(x+3, 46, 40, 40, c, hi)
  P = ('.XXXX.XXXX.', 'XX..XXX..XX', 'X....X....X', 'X...X.X...X', 'XX.X...X.XX', '.XXX...XXX.', '..XXXXXXX..', '...........')
  for j, row in enumerate(P):
    for i, v in enumerate(row):
      if v == 'X': r(x+18+i, 32+j, 1, 1, WOOD_D)
  for i, j in ((3, 0), (8, 1), (1, 4), (7, 6)): r(x+18+i, 32+j, 1, 1, SNOW)
  for a in (7, 28): r(x+a-3, 48, 2, 11, '#2C4F22'); r(x+a+9, 48, 2, 11, '#2C4F22')
  windows([(x+7, 49), (x+28, 49)], s)
  g = s == 'closed'; r(x+5, 67, 18, 12, INK); r(x+6, 68, 16, 10, LIT if is_open(s) else SHUT_D if g else OFF)
  if not g:
    for i in range(3): r(x+7+i*5, 74, 4, 3, WOOD); r(x+8+i*5, 74, 1, 1, '#FBE3A0')
  for i in range(5): r(x+4+i*4, 64, 4, 4 if i % 2 else 3, SNOW if i % 2 else BLUE)
  door(x+29, is_open(s), dr, g)
  spots('roof', (24, 20, 20, 20)); spots('over', (11, 64))
  if s in ('offer', 'accepted'): bunting(x+3, 46, 40); flag(x+22, 6, 19)
def citygate(x, s):
  "An old gate: two stout towers, a taller one between, a blue and white diamond band."
  c, hi, b, dr = RAMP['stone']
  box(x+13, 30, 20, 56, c, hi); brick(x+13, 44, 20, 20, b)
  for j in range(12): w = 11-j*5//6; r(x+22-w, 29-j, 2*w+2, 1, INK); r(x+23-w, 29-j, 2*w, 1, TILE); r(x+23-w, 29-j, 2, 1, TILE_L)
  r(x+20, 17, 6, 2, SNOW); r(x+11, 28, 24, 2, SNOW)
  r(x+18, 34, 10, 10, INK); r(x+19, 35, 8, 8, SNOW); r(x+22, 36, 1, 4, INK); r(x+22, 39, 3, 1, INK)
  for i in range(18):
    for j in range(6): r(x+14+i, 50+j, 1, 1, BLUE if ((i+j)//3+(i-j+12)//3) % 2 else SNOW)
  for t in (x, x+33):
    box(t, 46, 13, 40, c, hi); brick(t, 60, 13, 26, b)
    for i in (0, 5, 10): r(t+i-1, 41, 5, 5, INK); r(t+i, 42, 3, 5, c); r(t+i-1, 40, 5, 2, SNOW)
  windows([(x+3, 51), (x+35, 51), (x+3, 68), (x+35, 68)], s); door(x+18, is_open(s), dr, s == 'closed')
  spots('roof', (40, 3, 3, 3), (40, 38, 38, 38)); spots('over', (6, 67), (39, 67))
  if s in ('offer', 'accepted'): bunting(x+13, 58, 20); flag(x+22, 5, 14)
# Istanbul
def stonetower(x, s):
  "A round stone tower with a cone roof and a walk around the top."
  c, hi, b, dr = RAMP['stone']
  box(x+11, 34, 24, 52, c, hi); brick(x+11, 52, 24, 34, b)
  for j in range(22): w = 1+j//2; r(x+22-w, 9+j, 2*w+2, 1, INK); r(x+23-w, 9+j, 2*w, 1, TIN_D); r(x+23-w, 9+j, 1+j//8, 1, TIN)
  r(x+22, 5, 2, 5, INK); r(x+15, 24, 7, 1, SNOW); r(x+18, 18, 4, 1, SNOW); r(x+9, 30, 28, 2, SNOW)
  for i in range(4): r(x+13+i*6, 34, 3, 5, INK); r(x+14+i*6, 35, 1, 4, LIT if s == 'applied' or is_open(s) else OFF)
  r(x+8, 40, 30, 4, INK); r(x+9, 41, 28, 2, hi); r(x+9, 40, 28, 1, SNOW)
  windows([(x+13, 48), (x+25, 48), (x+19, 48)][:2], s); door(x+18, is_open(s), dr, s == 'closed')
  if s in ('offer', 'accepted'): bunting(x+11, 62, 24); flag(x+33, 21, 20)
def bayhouse(x, s):
  "A tall wooden house with a bay window that leans over the street."
  c, hi, b, dr = RAMP['rose']; box(x+4, 40, 38, 46, c, hi)
  for y in range(43, 86, 4): r(x+6, y, 36, 1, b)
  for j in range(8): r(x+2-j//2+3, 32+j, 36+2*(j//2), 1, INK); r(x+6-j//2, 32+j, 34+2*(j//2), 1, TILE)
  r(x+1, 39, 44, 2, INK); snow(x+3, 33, 40)
  r(x+11, 43, 24, 21, INK); r(x+12, 44, 22, 19, hi); r(x+10, 42, 26, 2, SNOW)
  for k in range(3): r(x+13+k, 64+k, 2, 1, INK); r(x+31-k, 64+k, 2, 1, INK)
  windows([(x+14, 48), (x+24, 48), (x+8, 70)], s); door(x+27, is_open(s), dr, s == 'closed')
  spots('roof', (30, 5, 35, 25)); spots('over', (17, 42))
  if s in ('offer', 'accepted'): bunting(x+12, 45, 22); flag(x+22, 11, 20)

def teahouse(x):
  "Home. Always lit, always open. The only building with no states."
  c, hi, b, dr = RAMP['plaster']
  box(x, 46, 46, 40, c, hi); brick(x, 46, 46, 14, b); snow(x, 46, 46)
  # caydanlik: two stacked pots
  r(x+11, 31, 22, 13, INK); r(x+12, 32, 20, 11, TIN); r(x+12, 32, 3, 11, SNOW); r(x+12, 41, 20, 2, TIN_D)
  r(x+6, 33, 6, 3, INK); r(x+7, 34, 5, 1, TIN); r(x+33, 33, 5, 2, INK); r(x+36, 33, 2, 8, INK); r(x+33, 39, 5, 2, INK)
  r(x+15, 21, 14, 10, INK); r(x+16, 22, 12, 8, RED); r(x+16, 22, 2, 8, '#F07068'); r(x+11, 23, 5, 2, INK); r(x+29, 23, 4, 2, INK); r(x+31, 23, 2, 6, INK); r(x+29, 27, 4, 2, INK)
  r(x+18, 19, 8, 2, INK); r(x+21, 17, 2, 2, INK); steam(x+3, 10)
  # sign: chai
  r(x+13, 49, 20, 9, INK)
  for px, rows in ((15, ('111', '100', '100', '100', '111')), (19, ('101', '101', '111', '101', '101')), (23, ('111', '101', '111', '101', '101')), (27, ('111', '010', '010', '010', '111'))):
    for j, row in enumerate(rows):
      for i, v in enumerate(row):
        if v == '1': r(x+px+i, 51+j, 1, 1, LIT)
  awning(x-1, 61, (6, 4, 4, 4, 4, 4, 4, 4, 4, 4, 6), 4)
  r(x-1, 60, 48, 1, INK)
  r(x+3, 68, 21, 13, INK); r(x+4, 69, 19, 11, LIT)
  r(x+8, 71, 5, 7, TEA); r(x+8, 71, 5, 1, SNOW); r(x+9, 74, 3, 1, TEA_L); r(x+7, 78, 7, 1, INK)
  r(x+16, 73, 4, 5, TEA); r(x+16, 73, 4, 1, SNOW); r(x+15, 78, 6, 1, INK)
  door(x+33, True, dr)
  spots('roof', (43, 2, 38, 2), (43, 2, 38, 38)); spots('over', (39, 60))

def plot(x):
  "A saved job: an empty plot with a sign."
  r(x+2, 82, 44, 4, SNOW); r(x+8, 80, 30, 2, SNOW)
  for i in range(0, 48, 8): r(x+i, 74, 3, 12, INK); r(x+i, 75, 2, 11, WOOD); r(x+i, 73, 3, 1, SNOW)
  r(x, 78, 46, 3, INK); r(x, 78, 46, 1, WOOD)
  r(x+22, 60, 3, 22, INK); r(x+12, 52, 24, 13, INK); r(x+13, 53, 22, 11, PAPER); r(x+16, 56, 16, 1, INK); r(x+16, 59, 11, 1, INK); r(x+12, 50, 24, 2, SNOW)
  spots('roof', (50, 16, 26, 20))

# ---------- the tea glass: logo and progress meter ----------
GLASS = [(3, 13), (3, 13), (4, 12), (4, 12), (5, 11), (5, 11), (5, 11), (4, 12), (4, 12), (3, 13), (3, 13), (3, 13), (4, 12)]
def glass(level, hot=False):
  "level 0..5. Narrow waist, small saucer. 16 x 24."
  new(16, 24); top = 7; full = [None, 10, 8, 6, 4, 2][level]
  for k, (a, b) in enumerate(GLASS):
    y = top+k; r(a-1, y, b-a+2, 1, INK); r(a, y, b-a, 1, TEA if full is not None and k >= full else '#E6F1F7')
    if full is not None and k == full: r(a, y, b-a, 1, TEA_L)
    r(a+1, y, 1, 1, SNOW if full is None or k < full else TEA_L)
  r(4, 20, 8, 1, INK); r(5, 20, 6, 1, TEA if full is not None else '#E6F1F7')
  r(1, 21, 14, 1, INK); r(2, 21, 12, 1, SNOW); r(6, 21, 4, 1, RED); r(2, 22, 12, 1, INK); r(3, 22, 10, 1, SNOW); r(3, 23, 10, 1, INK)
  if hot: r(5, 3, 1, 3, SNOW_D); r(6, 1, 1, 2, SNOW_D); r(9, 2, 1, 3, SNOW_D); r(10, 0, 1, 2, SNOW_D)

# ---------- the logo ----------
C = ('..XXXXX', '.XXXXXX', 'XXX....', 'XX.....', 'XX.....', 'XX.....', 'XXX....', '.XXXXXX', '..XXXXX')
AA = ('.XXXXX.', 'XXXXXXX', '.....XX', '.XXXXXX', 'XXXXXXX', 'XX...XX', 'XX...XX', 'XXXXXXX', '.XXXXXX')
HH = ('XX.....', 'XX.....', 'XX.....', 'XX.....', 'XXXXXX.', 'XXXXXXX', 'XX...XX', 'XX...XX', 'XX...XX', 'XX...XX', 'XX...XX', 'XX...XX', 'XX...XX')
CURL = (1, 0, 0, 1, 2, 2, 1)     # one curl of steam: how far each row leans
def curl(x, y, c, shade=None, rows=CURL, flip=False):
  for j, o in enumerate(rows):
    o = 2-o if flip else o
    if shade: r(x+o+1, y+j, 2, 1, shade)
    r(x+o, y+j, 2, 1, c)
def wordmark(letter, hot, pane):
  "c, h, a, and an i that is a hot glass of tea: the steam is its dot. 34 x 17."
  new(34, 17)
  for ox, oy, g in ((0, 7, C), (8, 3, HH), (16, 7, AA)):
    for j, row in enumerate(g):
      for i, v in enumerate(row):
        if v == 'X': r(ox+i, oy+j, 1, 1, letter)
  for j, (a, b) in enumerate(((0, 7), (0, 7), (1, 6), (1, 6), (0, 7), (0, 7), (0, 7), (1, 6))):
    r(25+a, 7+j, b-a+1, 1, letter)
    if j < 7: r(26+a, 7+j, b-a-1, 1, pane if j == 0 else TEA_L if j == 1 else TEA)
    if 1 < j < 7: r(26+a, 7+j, 1, 1, TEA_L)
  r(24, 15, 10, 1, letter)
  curl(27, 0, hot, rows=(1, 0, 0, 1, 2, 1))
def badge():
  "The tea house window: awning, light, a hot glass of tea. 32 x 32."
  new(32, 32); r(0, 0, 32, 32, INK); r(2, 6, 28, 24, LIT); awning(0, 1, (7, 6, 6, 6, 7), 4)
  for x in (11, 17): curl(x, 7, SNOW, RAMP['straw'][2])
  for k, w in enumerate((7, 7, 6, 6, 5, 5, 6, 6, 7, 7, 7, 6)):
    y = 15+k; r(16-w-1, y, 2*w+2, 1, INK); r(16-w, y, 2*w, 1, '#E6F1F7' if k < 2 else TEA_L if k == 2 else TEA)
    r(17-w, y, 2, 1, SNOW if k < 2 else TEA_L)
  r(8, 27, 16, 1, INK); r(6, 28, 20, 2, INK); r(7, 28, 18, 1, SNOW); r(13, 28, 6, 1, RED)

# ---------- derived versions ----------
def _h(c): return tuple(int(c[i:i+2], 16) for i in (1, 3, 5))
DAWN = {_h(a): _h(b) for a, b in (('#FFD84B', '#F6F1D2'), ('#FFD84C', '#8E9C86'), ('#8FC3C4', '#2A4F68'), (SNOW, '#C3D5E8'), ('#E9F5FA', '#B4C9DE'), (SNOW_D, '#8FAAC4'), ('#B9D4E2', '#7E9BB8'), ('#58708C', '#30445F'), (INK, '#111D30'))}
FACES = {_h(c) for c in FACE}
SKY = {_h('#A9DDF0'), _h('#CFEEF6')}
BAND = [_h(c) for c in ('#14264A', '#1D3A62', '#2F587F', '#6F8FA0', '#EBB083')]; EDGE = [22, 40, 54, 66]
def dawn(src):
  "Lit windows keep full strength while everything else cools down, faces less than the rest: each one can be seen at night."
  o = src.copy(); p = o.load()
  for y in range(o.size[1]):
    for x in range(o.size[0]):
      *c, a = p[x, y]; c = tuple(c)
      if not a or c in (_h(LIT), _h(GLOW)): continue
      if c in SKY:
        i = sum(y >= e for e in EDGE)
        for k, e in enumerate(EDGE):
          if e-5 <= y < e and (x+y) % 2 == 0 and (y >= e-2 or y % 2 == 0): i = k+1
        c = BAND[i]
      elif c in FACES: c = (int(c[0]*.84), int(c[1]*.8), int(c[2]*.84))
      else: c = DAWN.get(c) or (int(c[0]*.66), int(c[1]*.68), int(c[2]*.82))
      p[x, y] = (*c, 255)
  return o
def close_down(src):
  "Closed: drains 75% of the color. Ink, snow and door boards stay."
  o = src.copy(); p = o.load(); keep = {_h(INK), _h(SNOW), _h(WOOD)}
  for y in range(o.size[1]):
    for x in range(o.size[0]):
      *c, a = p[x, y]; c = tuple(c)
      if a and c not in keep:
        l = int((.3*c[0]+.59*c[1]+.11*c[2])*.75+38); p[x, y] = (int(l*.75+c[0]*.25), int(l*.78+c[1]*.22), int(l*.82+c[2]*.18), 255)
  return o
def save(name, src=None):
  src = src or im; f = os.path.join(OUT, name); os.makedirs(os.path.dirname(f), exist_ok=True)
  src.save(f+'-day.png'); dawn(src).save(f+'-dawn.png')

def scenery():
  new(16); r(6, 60, 1, 28, INK); r(4, 55, 5, 5, INK); r(5, 56, 3, 3, LIT); r(5, 87, 3, 1, INK); save('scene/lamp')
  new(20)
  for j in range(20): r(9-j//3-1, 65+j, 2*(j//3)+3, 1, '#1F6B4F' if j % 6 else SNOW)
  r(8, 85, 3, 4, '#6B3E1E'); save('scene/tree')
  new(32, 16); r(2, 5, 24, 4, SNOW); r(7, 2, 11, 4, SNOW); r(5, 9, 16, 1, SNOW_D); save('scene/cloud')
  new(16, 16); r(4, 1, 8, 12, '#FFD84B'); r(2, 3, 12, 8, '#FFD84B'); save('scene/sun-moon')
  walker(0); save('scene/person')
  new(8)
  for j in range(78): r(2, 10+j, 4, 1, INK); r(3, 10+j, 2, 1, SNOW if ((j+0)//5) % 2 else BLUE)
  r(0, 22, 8, 3, '#1F6B4F'); r(1, 21, 2, 1, RED); r(5, 25, 2, 1, RED); r(1, 34, 6, 2, '#1F6B4F'); save('scene/maypole')
  new(14, 12); r(2, 4, 9, 6, INK); r(3, 5, 7, 4, '#F08A4B'); r(9, 1, 5, 6, INK); r(10, 2, 3, 4, '#F08A4B'); r(9, 0, 1, 2, INK); r(13, 0, 1, 2, INK); r(12, 3, 1, 1, INK); r(0, 1, 2, 5, INK); r(3, 9, 2, 2, INK); r(8, 9, 2, 2, INK); r(5, 5, 1, 2, SNOW); save('scene/cat')
  new(12, 6); r(0, 1, 4, 1, SNOW); r(3, 2, 2, 2, SNOW); r(5, 3, 2, 2, SNOW); r(7, 2, 2, 2, SNOW); r(8, 1, 4, 1, SNOW); r(6, 4, 1, 1, LIT); save('scene/gull')
  new(30, 30); r(0, 2, 30, 6, INK)
  for i in range(7): r(1+i*4, 3, 4, 4, RED if i % 2 == 0 else SNOW)
  r(3, 8, 1, 6, INK); r(26, 8, 1, 6, INK); r(1, 14, 28, 11, INK); r(2, 15, 26, 9, RED); r(4, 16, 22, 5, PAPER)
  for i in range(4): r(5+i*5, 17, 4, 3, WOOD_D); r(6+i*5, 18, 2, 1, PAPER)
  for w in (5, 20): r(w, 23, 6, 6, INK); r(w+2, 25, 2, 2, TIN)
  save('scene/simit-cart')
  new(360); r(0, 0, 360, GROUND, '#A9DDF0'); rnd = random.Random(9)
  for y in range(50, GROUND):
    for x in range(360):
      if y > 66 or ((x+y) % 2 == 0 and y % 2 == 0): im.putpixel((x, y), (*_h('#CFEEF6'), 255))
  peaks = [(20, 40), (58, 30), (96, 44), (138, 34), (178, 46), (214, 28), (252, 42), (292, 33), (334, 45)]   # the Alps
  for x in range(360):
    y = min(top+abs((x-px+180) % 360-180)*(.8 if px % 4 else 1.05)+(1 if (x*7) % 5 < 2 else 0) for px, top in peaks); y = int(y)
    if y < 72: d.line([x, y, x, GROUND], fill='#86AECB'); d.line([x, y, x, y+max(1, (56-y)//2+(x*5) % 4)], fill=SNOW)
  hill = [int(66+6*math.sin(2*t)+3*math.sin(6*t)) for t in (2*math.pi*x/360 for x in range(360))]
  HILLS[:] = [[x, max(hill[(x+c) % 360] for c in range(5, 13))] for x in range(51, 360, 60)]+[[50, 32], [170, 48]]
  for x, q in enumerate(hill): d.line([x, q, x, GROUND], fill='#8FC3C4'); d.line([x, q, x, q+2], fill=SNOW)
  r(0, 86, 360, 18, '#E9F5FA'); r(0, 91, 360, 1, '#B9D4E2'); r(0, 92, 360, 9, '#58708C'); r(0, 101, 360, 3, '#E9F5FA')
  for x in range(4, 360, 18): r(x, 96, 8, 1, '#FFD84C')
  for _ in range(50): im.putpixel((rnd.randrange(360), rnd.randrange(60)), (255, 255, 255, 255))
  save('scene/background')

# ---------- wallpaper: one step lighter or darker than the wall, never more ----------
def art(x, y, rows, key):
  for j, row in enumerate(rows):
    for i, v in enumerate(row):
      if v in key: r(x+i, y+j, 1, 1, key[v])
W_GLASS = ('..X...X..', '...X...X.', '..X...X..', '.........', 'XXXXXXXXX', '.XXXXXXX.', '.XXXXXXX.', '..XXXXX..', '..XXXXX..', '.XXXXXXX.', '.XXXXXXX.', '..XXXXX..', 'XXXXXXXXX')
W_TULIP = ('X..X..X', 'XX.X.XX', 'XXXXXXX', 'XXXXXXX', '.XXXXX.', '..XXX..', '...X...', 'X..X..X', 'XX.X.XX', '.XXXXX.', '...X...', '...X...')
W_PRETZEL = ('.XXXX.XXXX.', 'XX..XXX..XX', 'X....X....X', 'X...X.X...X', 'XX.X...X.XX', '.XXX...XXX.', '..XXXXXXX..')
W_STAMP = ('XXXXXXXXXXX', 'X.........X', 'X.XXXXXXX.X', 'X.XXXXXXX.X', 'X.........X', 'XXXXXXXXXXX')
WALLS = {'desk': ('#2F587F', '#3D6A92', '#264A6E', '#3D6A92'), 'desk-dark': ('#0D1728', '#1C2C47', '#1A2A44', '#2A3F60'),
         'paper': (None, None, '#DEE7F0', '#F1F5F9'), 'paper-dark': (None, None, '#1D2E49', '#131F33')}
def pattern(c):
  "16 x 16. Single dots. Small enough that no paper can cut one in half."
  new(16, 16); r(3, 3, 1, 1, c); r(11, 11, 1, 1, c)
def foot(base, motif, city, hole):
  "240 x 56. The border at the foot of the wall: a row of small pictures, then the city. Nothing may cover it."
  frieze(city, hole); sky = im; new(240, 56); r(0, 0, 240, 56, base)
  for k in range(8): m = (W_GLASS, W_TULIP, W_PRETZEL, W_STAMP)[k % 4]; art(15+k*30-len(m[0])//2, 9-len(m)//2, m, {'X': motif}); r(k*30, 8, 1, 3, motif); r(k*30-1, 9, 3, 1, motif)
  r(239, 9, 1, 1, motif); im.paste(sky, (0, 24), sky)
def frieze(c, hole):
  "240 x 32. The city along the foot of the wall: Munich, the Alps, a bridge, Istanbul."
  new(240, 32)
  def dome(x, y, w):
    for j in range(w//2+1): q = int(math.sqrt(max(0, (w/2)**2-(w/2-j)**2))); r(x+w//2-q, y+j, 2*q+1, 1, c)
  def cone(x, y, w):
    for j in range(w): r(x+w//2-j//2, y+j, 2*(j//2)+1, 1, c)
  def holes(*q):
    for x, y in q: r(x, y, 2, 3, hole)
  r(0, 29, 240, 3, c)
  for x, w, h in ((0, 12, 8), (12, 9, 11), (46, 10, 9), (56, 12, 12), (84, 8, 8), (92, 12, 10), (222, 9, 11), (231, 9, 8)): r(x, 30-h, w-1, h, c); holes((x+2, 33-h), (x+w-5, 33-h))
  for x in (22, 34): r(x, 12, 7, 18, c); dome(x, 7, 6); r(x+3, 5, 1, 3, c); holes((x+2, 15), (x+2, 22))       # two round caps
  r(28, 20, 7, 10, c)
  r(70, 14, 9, 16, c); cone(70, 4, 9); r(70, 11, 9, 4, c); holes((73, 15), (73, 22)); r(66, 22, 18, 8, c)       # the clock spire
  for x in range(100, 152):                                                                                       # hills, and the water
    y = int(min(15+abs(x-116)*.8, 19+abs(x-134)*.7)); r(x, min(y, 29), 1, 32-min(y, 29), c)
  for x in (150, 180): r(x, 10, 3, 20, c)                                                                         # the bridge
  for x in range(140, 194):
    y = 11+int(12*(1-((x-166.5)/14)**2)) if 152 <= x <= 180 else 11+abs(x-(151 if x < 160 else 181)); r(x, y, 1, 1, c)
    if x % 4 == 0: r(x, y, 1, max(0, 25-y), c)
  r(136, 25, 62, 2, c)
  r(200, 14, 9, 16, c); r(198, 14, 13, 2, c); cone(200, 4, 9); holes((203, 18), (203, 24)); r(211, 21, 11, 9, c); r(210, 19, 13, 2, c); holes((213, 23), (218, 23))   # the stone tower
def ground(base='#E9F5FA', q=SNOW_D, dot=SNOW):
  "60 x 60 of untouched snow, for the pages under the street."
  new(60, 60); r(0, 0, 60, 60, base)
  for x, y, w in ((6, 8, 5), (12, 9, 3), (34, 20, 6), (40, 21, 2), (14, 37, 4), (47, 48, 5), (24, 52, 3)): r(x, y, w, 1, q)
  for x, y in ((25, 6), (52, 11), (6, 24), (50, 33), (31, 41), (9, 53)): r(x, y, 1, 1, dot)

# ---------- small films: 4 frames side by side, frame 0 is the still ----------
CAT = ('..O...O.........', '..OO.OO.........', '..OOOOO.........', '..OKOKO.........', '..OOPOO.........', '...OOOOOOOO.....', '...WWOOOOOOO....', '...WWOOOOOOO....', '...WOOOOOOOO....', '...OOOOOOOOO....')
CAT_W = ('..O...A.........', '..OO.AA.........', '..OOOAO.........', '..OKOKO.........', '..OOPOO.........', '...OOOBBBOO.....', '...WWOBBBBOA....', '...WWOOBBOAA....', '...WOOOOOOAA....', '...OOOOOOOOA....')
PROWL = ('..O...A.........', '..OO.AA.........', '..OOOAO.........', '..OKOKO.........', '..OOPOOOOOOOO...', '...WOOBBBOOAA...', '...WWOBBBBOAA...', '...WWOOBBOOAA...')
def fur(coat, rows, x, y, tail, legs=(), blink=False, stripes=0):
  "One cat: the ink round it, the coat, then the stripes. White is the coat with patches."
  c, dark, eye = COAT[coat]; patched = coat == 'white'; K = {'O': c, 'A': SHUT_D if patched else c, 'B': '#F08A4B' if patched else c, 'W': SNOW, 'P': '#C9566B', 'D': dark, 'K': dark if blink else eye}
  for a, b in [(x+i, y+j) for j, row in enumerate(rows) for i, v in enumerate(row) if v != '.']+tail+[(a, b) for a, b, _ in legs]:
    for i, j in ((0, -1), (-1, 0), (1, 0), (0, 1)):
      if 0 <= a+i < im.width and 0 <= b+j < im.height: im.putpixel((a+i, b+j), (*_h(INK), 255))
  art(x, y, rows, K)
  for a, b in tail: r(a, b, 1, 1, K['A'])
  for a, b, v in legs: r(a, b, 1, 1, SNOW if b == 12 and v == 'O' and coat != 'grey' else K[v])
  if stripes and not patched:
    for a in (7, 9, 11): r(a, y+stripes, 1, 2, dark)
def cat(f, coat):
  "Sits on top of a paper. Tail, blink, tail."
  tail = {0: [(13, 11), (14, 11), (15, 10), (15, 9)], 1: [(13, 11), (14, 10), (15, 9), (15, 8), (14, 7)], 2: [(13, 11), (14, 11), (15, 10), (15, 9)], 3: [(13, 11), (14, 11), (15, 11), (16, 11)]}[f]
  new(18, 14); fur(coat, CAT_W if coat == 'white' else CAT, 1, 2, tail, blink=f == 2, stripes=5)
def prowl(f, coat):
  "The same cat, walking to the left. Near legs in the color of the coat, far ones darker."
  y = 2-f % 2
  legs = (((3, 'O'), (6, 'D'), (9, 'D'), (12, 'O')), ((4, 'O'), (5, 'D'), (10, 'D'), (11, 'O')), ((3, 'D'), (6, 'O'), (9, 'O'), (12, 'D')), ((4, 'D'), (5, 'O'), (10, 'O'), (11, 'D')))[f]
  new(18, 14); fur(coat, PROWL, 0, y, [(13, y+4), (14, y+3), (14, y+2), (14, y+1), ((15, 14, 13, 14)[f], y)], [(a, b, v) for a, v in legs for b in range(y+8, 13)], stripes=4)
LOAF = ('..O...A......', '..OO.AA.BBB..', '..OKOKOBBBBO.', '..OOPOOOBBOAA')
def loaf(f, coat):
  "Lies on a ledge, which is row 9, and lets the tail hang down before it. Awake, then asleep."
  tail = [(12, 9), (12, 10)]+{0: [(12, 11), (11, 12)], 1: [(12, 11)], 2: [(13, 11), (14, 11)], 3: [(12, 11)]}[f]
  new(18, 14); fur(coat, LOAF, 0, 5, tail, blink=f > 0, stripes=2)
SMALL = ('O.A.....', 'OOA.....', 'OOOBBOAA', '.OOBBOAA')
def small(f, coat):
  "Far away on the hills, walking to the left. In the corner of a picture as large as the others."
  tail = [(12, 9), (12, 8), ((12, 13, 12, 11)[f], 7)]; legs = ((5, 'O'), (7, 'D'), (9, 'D'), (11, 'O')) if f % 2 else ((6, 'O'), (10, 'O'))
  new(18, 14); fur(coat, SMALL, 4, 7, tail, [(a, b, v) for a, v in legs for b in (11, 12)])
STEAM = (((3, 0), (2, 1), (3, 2), (3, 3), (7, 1), (6, 2), (7, 3)), ((2, 0), (3, 1), (3, 2), (2, 3), (6, 0), (7, 1), (7, 2), (6, 3)), ((3, 0), (3, 1), (2, 2), (3, 3), (7, 0), (6, 1), (6, 2)), ((3, 1), (2, 2), (2, 3), (6, 0), (6, 1), (7, 2), (7, 3)))
def tea(f):
  "A small hot glass for the desk."
  new(12, 17)
  for x, y in STEAM[f]: r(x+1, y, 1, 1, SNOW)
  for k, (a, w) in enumerate(((2, 8), (2, 8), (3, 6), (3, 6), (3, 6), (2, 8), (2, 8), (3, 6))): r(a-1, 5+k, w+2, 1, INK); r(a, 5+k, w, 1, '#E6F1F7' if k == 0 else TEA_L if k == 1 else TEA); r(a, 5+k, 1, 1, SNOW if k < 1 else TEA_L)
  r(3, 13, 6, 1, INK); r(4, 13, 4, 1, TEA); r(0, 14, 12, 1, INK); r(1, 14, 10, 1, SNOW); r(4, 14, 4, 1, RED); r(1, 15, 10, 1, INK); r(2, 15, 8, 1, SNOW); r(2, 16, 8, 1, INK)
POT = {'R': RED, 'L': '#F07068', 'Q': RAMP['post'][2], 'W': SNOW, 'T': TIN, 'D': TIN_D, 'Y': LIT, 'O': RAMP['copper'][0], 'P': PAPER, 'K': INK}
POT_STEAM = (((7, 0), (8, 1), (10, 1), (0, 8), (1, 9)), ((8, 0), (7, 1), (10, 0), (1, 8), (0, 9)), ((8, 0), (0, 7), (0, 8), (1, 9)), ((7, 0), (7, 1), (0, 7), (1, 8)))
LEVELS = {'full': 4, 'half': 2, 'little': 1, 'empty': 0, 'closed': 5}      # how many of the 5 rows inside a pot are filled. A full one keeps a row of air
def pot(works):
  "The double teapot of the header: over a fire with steam, or cold. The insides are open, and a level lies behind each. 17 x 19."
  new(17, 19); art(0, 2-(works and FRAME == 2), ('.......QQ', '....LRRRRRRR'), POT)
  art(0, 4, ('..R.L......R.RR', '..RRL......RR..R', '...RL......RR..R', '....L......RR..R', '....L......R.RR', '....QQQQQQQQ', '...WTTTTTTTTD', '.W.W........D.DD',
    '.WWW........DD..D', '..WW........DD..D', '...W........DD..D', '...W........D.DD', '...DDDDDDDDDD', '...D........D', '..DDDDDDDDDDDD'), POT)
  if works:
    art(4, 17, (('OYOYYOYO', 'OOYYOYYO', 'OYYOYYOO', 'YOYYOYOY')[FRAME],), POT)
    for x, y in POT_STEAM[FRAME]: r(x, y, 1, 1, SNOW)
def levels():
  "A column of 8 x 10 for each level: tea for the upper pot, 6 wide, over water for the lower one, 8 wide. Closed is the pot itself: nobody can look in."
  new(8*len(LEVELS), 10)
  for c, (name, n) in enumerate(LEVELS.items()):
    for y, w, fill, top, shut in (0, 6, TEA_L, '#F9B183', RED), (5, 8, '#5E9BE8', SNOW_D, TIN):
      r(8*c, y, w, 5, shut) if name == 'closed' else n and r(8*c, y+5-n, w, n, fill)
      if 1 < n < 5: r(8*c, y+5-n, w, 1, top)
def pots():
  "The header is dark in both themes, so there is no night version."
  global FRAME
  os.makedirs(os.path.join(OUT, 'pot'), exist_ok=True); o = Image.new('RGBA', (68, 19))
  for f in range(4): FRAME = f; pot(True); o.paste(im, (17*f, 0))
  FRAME = 0; o.save(os.path.join(OUT, 'pot/work.png')); pot(False); im.save(os.path.join(OUT, 'pot/rest.png'))
  levels(); im.save(os.path.join(OUT, 'pot/levels.png'))
  new(5, 5); art(0, 0, ('PPPPP', 'PKKKP', 'PPPPP', 'PKKPP', 'PPPPP'), POT); im.save(os.path.join(OUT, 'pot/note.png'))
def books():
  new(22, 15)
  for x, y, w, c, hi in ((1, 11, 20, '#2E9C8F', '#5CC2B5'), (3, 7, 17, '#C9566B', '#E58494'), (2, 3, 15, '#7C6FB0', '#9D92CB')): r(x-1, y-1, w+2, 5, INK); r(x, y, w, 3, c); r(x, y, 2, 3, hi); r(x+w-4, y, 2, 3, PAPER)
def stir(f):
  "Waiting: the spoon goes round. 16 x 24, like the tea glass."
  glass(4); x = (8, 10, 8, 6)[f]; r(x, 2, 1, 7, TIN_D); r(x+1, 2, 1, 7, INK); r(x-1, 1, 3, 2, TIN); r(5, 11, 6, 1, TEA_L); r((9, 7, 5, 7)[f], 12, 2, 1, TEA_L)
def tram(wall, hi, low, f):
  new(56, 24); r(1, 5, 54, 15, INK); r(2, 6, 52, 13, wall); r(2, 13, 52, 5, low); r(2, 6, 2, 12, hi); r(4, 3, 48, 2, INK); r(5, 3, 46, 1, SNOW)
  for x in (4, 13, 31, 40): r(x, 7, 8, 6, INK); r(x+1, 8, 6, 5, GLOW)
  r(22, 7, 8, 12, INK); r(23, 8, 3, 10, GLOW); r(27, 8, 3-1, 10, GLOW); r(49, 7, 5, 6, INK); r(50, 8, 4, 5, GLOW)
  r(26, 0, 1, 3, INK); r(23, 0, 8, 1, INK)
  for x in (9, 15, 38, 44): r(x, 19, 5, 4, INK); r(x+1+(f % 2), 20+(f//2), 1, 1, TIN)
def gull(f):
  new(12, 8)
  if f % 2 == 0: r(0, 1, 4, 1, SNOW); r(3, 2, 2, 2, SNOW); r(5, 3, 2, 2, SNOW); r(7, 2, 2, 2, SNOW); r(8, 1, 4, 1, SNOW)
  else: r(5, 3, 2, 2, SNOW); r(2, 4, 3, 1, SNOW); r(7, 4, 3, 1, SNOW); r(1, 5, 2, 2, SNOW); r(9, 5, 2, 2, SNOW)
def walker(f):
  "The person, walking. Frame 0 is the standing picture."
  new(16, 24); x, y = 1, 11; k = f % 2; y -= k
  r(x+1, y-6, 6, 6, INK); r(x+2, y-4, 4, 4, FACE[0]); r(x+1, y-7, 6, 2, '#D8433B'); r(x+3, y-8, 2, 1, SNOW); r(x, y, 8, 7, INK); r(x+1, y, 6, 6, BLUE); r(x+1, y, 6, 1, LIT)
  r(x+8, y+2, 5, 5, WOOD_D); r(x+9, y+1, 3, 1, INK)
  for a in {0: (1, 5), 1: (0, 6), 2: (2, 4), 3: (0, 6)}[f]: r(x+a, y+7, 2, 4+k, INK)
# Ten people in the clothes of a working day. Hair and clothes tell them apart, never a feature of a face.
# 10 pixels wide from the left edge, the bag beside them. Each has one red thing and the brown bag.
HEAD = {                                  # h: the side of the hair in the light
  'round': ('..KKKKKK..', '.KhhHHHHK.', 'KhhHHHHHHK', 'KhHSSSSHHK', 'KHHSSSSHHK', '.KHSSSSHK.', '..KSSSSK..', '...KSSK...'),
  'parted': ('...KKKK...', '..KHHHHK..', '..KhHHHK..', '..KhSSHK..', '..KSSSSK..', '..KSSSSK..', '..KSSSSK..', '...KSSK...'),
  'long': ('..KKKKKK..', '.KhHHHHHK.', '.KhHHHHHK.', '.KhSSSHHK.', '.KHSSSSHK.', '.KHSSSSHK.', '.KHSSSSHK.', '.KHKSSKHK.'),
  'short': ('...KKKK...', '..KhHHHK..', '..KHHHHK..', '..KSSSSK..', '..KSSSSK..', '..KSSSSK..', '..KSSSSK..', '...KSSK...'),
  'bob': ('..KKKKKK..', '.KhhHHHHK.', '.KhHHHHHK.', '.KhHSSSHK.', '.KhSSSSHK.', '.KhSSSSHK.', '.KHSSSSHK.', '..KKSSKK..'),
  'beard': ('...KKKK...', '..KhHHHK..', '..KHHHHK..', '..KSSSSK..', '..KSSSSK..', '..KHSSHK..', '..KHHHHK..', '...KHHK...'),
  'wrapped': ('...KKKK...', '..KRRRRK..', '.KRRRRRRK.', '.KRRSSRRK.', '.KRSSSSRK.', '.KRSSSSRK.', '.KRRSSRRK.', '..KRRRRK..'),
  'bald': ('...KKKK...', '..KSSSSK..', '..KSSSSK..', '..KSSSSK..', '..KSSSSK..', '..KSSSSK..', '..KSSSSK..', '...KSSK...'),
  'tail': ('...KKKK...', '..KhHHHK..', '..KhHHHHK.', '..KHSSHKhK', '..KSSSSKhK', '..KSSSSKhK', '..KSSSSKHK', '...KSSK.K.'),
  'fringe': ('..KKKKKK..', '.KhHHHHHK.', '.KhHHHHHK.', '.KHHHHSHK.', '..KSSSSK..', '..KSSSSK..', '..KSSSSK..', '...KSSK...'),
}
CHEST = {                                 # tie, scarf, or the ends of a head scarf over a shirt
  'tie': ('.KLWRRWCK.', '.KLWRRWCK.', '.KLDRRDCK.', '.KLCDDCCK.'), 'scarf': ('.KRRRRRRK.', '.KLRRDDCK.', '.KLRRDCCK.', '.KLRRCCCK.'), 'wrapped': ('.KLRRRRCK.', '.KLDWWDCK.', '.KLCDDCCK.', '.KLCCCCCK.')}
PEOPLE = {                                # face, hair, chest, clothes, and whether a skirt
  'bob': (0, 'grey', 'scarf', RAMP['plum'], 1), 'short': (3, 'black', 'tie', (WOOD, '#FFB07E', WOOD_D), 0),
  'tail': (1, 'jet', 'scarf', ('#34508F', '#5B78BC', '#263C70'), 1), 'beard': (0, 'brown', 'scarf', RAMP['teal'], 0),
  'long': (2, 'black', 'scarf', RAMP['leaf'], 1), 'bald': (2, 'black', 'tie', (SHUT_D, SHUT, SLATE), 0),
  'wrapped': (0, 'black', 'wrapped', RAMP['stone'], 0), 'fringe': (1, 'jet', 'tie', (TIN, SNOW, TIN_D), 0),
  'round': (3, 'black', 'scarf', (TIN_D, TIN, SHUT_D), 0), 'parted': (0, 'red', 'tie', RAMP['sea'], 0)}
def person(f, who):
  "One of them, walking. Frame 0 is the standing picture."
  face, hair, chest, c, skirt = PEOPLE[who]; K = {'K': INK, 'S': FACE[face], 'H': HAIR[hair][0], 'h': HAIR[hair][1], 'R': RED, 'W': SNOW, 'C': c[0], 'L': c[1], 'D': c[2]}
  new(16, 24); k = f % 2; y = 3-k
  art(0, y+8, CHEST[chest]+('.KLCCCCCK.', '.KSDDDDSK.'), K); r(9, y+10, 5, 5, WOOD_D); r(10, y+9, 3, 1, INK); r(8, y+10, 1, 1, FACE[face])
  if skirt:
    art(0, y+14, ('.KLCCCCCK.', '.KLCCCCCK.', '.KKKKKKKK.'), K)
    for a in {0: (2, 5), 1: (1, 6), 2: (3, 4), 3: (1, 6)}[f]: art(a, y+17, ('KSK',)*(1+k)+('KKK',), K)
  else:
    art(0, y+14, ('.KLCDDCCK.',), K)
    for a, leg in zip({0: (1, 5), 1: (0, 6), 2: (2, 4), 3: (0, 6)}[f], ('KLCK', 'KCCK')): art(a, y+15, (leg,)*(3+k)+('KKKK',), K)
  art(0, y, HEAD[who], K)
def snowfall():
  "120 x 104, laid over the sky. It falls one pixel at a time."
  new(120); rnd = random.Random(21)
  for n in range(16): x, y = rnd.randrange(118), rnd.randrange(102); r(x, y, 1+(n % 5 == 0), 1+(n % 5 == 0), SNOW)
def film(name, draw):
  "Puts 4 frames side by side in motion/."
  global FRAME
  fr = []
  for f in range(4): FRAME = f; draw(f); fr.append(im)
  FRAME = 0; w, h = fr[0].size; o = Image.new('RGBA', (w*4, h), (0, 0, 0, 0))
  for f, i in enumerate(fr): o.paste(i, (w*f, 0))
  save('motion/'+name, o)
POSES = {'sits': cat, 'walks': prowl, 'lies': loaf, 'far': small}
def cats():
  "One sheet for each coat: a row of 4 frames for each pose. So no picture is missing when a cat gets up."
  for coat in COAT:
    o = Image.new('RGBA', (72, 14*len(POSES)))
    for row, draw in enumerate(POSES.values()):
      for f in range(4): draw(f, coat); o.paste(im, (18*f, 14*row))
    save(f'motion/cat-{coat}', o)
def moves(t, s): return s in ('offer', 'accepted') or (t in ('kiln', 'windworks', 'lighthouse') and s in ('applied', 'interview'))
def motion():
  global STATE
  for t in TYPES:
    for s in STATES:
      if moves(t, s): STATE = s; film(f'{t}-{s}', lambda f, t=t, s=s: (new(60), globals()[t](6, s)))
  STATE = ''; film('teahouse-open', lambda f: (new(60), teahouse(6)))
  for n, fn in (('tea', tea), ('stir', stir), ('gull', gull), ('person', walker)): film(n, fn)
  for who in PEOPLE: film(f'person-{who}', lambda f, who=who: person(f, who))
  film('tram-munich', lambda f: tram(BLUE, '#6CA3EE', SNOW, f)); film('tram-istanbul', lambda f: tram(RED, '#F07068', '#B5322B', f))
  cats(); snowfall(); save('motion/snow'); books(); save('scene/books')
def walls():
  os.makedirs(os.path.join(OUT, 'wall'), exist_ok=True)
  for n, (base, dots, city, hole) in WALLS.items():
    if dots: pattern(dots); im.save(os.path.join(OUT, f'wall/pattern-{n}.png'))
    foot(base, dots, city, hole) if base else frieze(city, hole); im.save(os.path.join(OUT, f'wall/city-{n}.png'))
  ground(); save('wall/snow'); ground('#0F1B2E', '#1F3049', '#2E4463'); im.save(os.path.join(OUT, 'wall/snow-dark.png'))

def main():
  global STATE, TYPE
  for t in TYPES:
    TYPE = t
    for s in STATES:
      STATE = s; new(60); globals()[t](6, s); save(f'buildings/{t}-{s}', close_down(im) if s == 'closed' else im)
  STATE = ''; TYPE = 'teahouse'; new(60); teahouse(6); save('buildings/teahouse-open')
  TYPE = 'plot'; new(60); plot(6); save('buildings/plot-saved'); TYPE = ''
  scenery(); motion(); walls(); pots(); os.makedirs(os.path.join(OUT, 'brand'), exist_ok=True)
  for n in range(6): glass(n, n == 5); im.save(os.path.join(OUT, f'brand/tea-glass-{n}.png'))
  for n, args in (('on-dark', (SNOW, SNOW_D, '#E6F1F7')), ('on-light', (INK, TIN_D, '#E6F1F7'))):
    wordmark(*args); im.save(os.path.join(OUT, f'brand/wordmark-{n}.png')); im.resize((34*16, 17*16), 0).save(os.path.join(OUT, f'brand/wordmark-{n}-large.png'))
  badge()
  for z in (32, 64, 192, 512, 1024): im.resize((z, z), 0).save(os.path.join(OUT, f'brand/app-icon-{z}.png'))
  manifest = {'displayScale': 4, 'slot': {'w': 60, 'h': H}, 'groundY': GROUND, 'types': TYPES, 'sets': {'munich': MUNICH, 'istanbul': ISTANBUL, 'anywhere': ANYWHERE}, 'states': STATES, 'themes': ['dawn', 'day'],
    'building': 'buildings/{type}-{state}-{theme}.png', 'home': 'buildings/teahouse-open-{theme}.png', 'saved': 'buildings/plot-saved-{theme}.png',
    'background': {'file': 'scene/background-{theme}.png', 'tileWidth': 360}, 'scenery': {'lamp': [16, 104], 'tree': [20, 104], 'cloud': [32, 16], 'sun-moon': [16, 16], 'person': [16, 24], 'maypole': [8, 104], 'cat': [14, 12], 'gull': [12, 6], 'simit-cart': [30, 30], 'books': [22, 15]},
    'motion': {'file': 'motion/{type}-{state}-{theme}.png', 'frames': 4, 'moves': [f'{t}-{s}' for t in TYPES for s in STATES if moves(t, s)]+['teahouse-open'],
      'things': {'tea': [12, 17], 'stir': [16, 24], 'gull': [12, 8], 'person': [16, 24], 'tram-munich': [56, 24], 'tram-istanbul': [56, 24]}, 'snow': [120, 104]},
    'cats': {'file': 'motion/cat-{coat}-{theme}.png', 'size': [18, 14], 'frames': 4, 'coats': [*COAT], 'poses': [*POSES], 'spots': SPOTS, 'hills': HILLS},
    'people': {'file': 'motion/person-{name}-{theme}.png', 'size': [16, 24], 'frames': 4, 'names': [*PEOPLE], 'doors': {t: DOORS[t] for t in TYPES}},
    'wall': {'pattern': [16, 16], 'city-desk': [240, 56], 'city-paper': [240, 32], 'snow': [60, 60]},
    'pot': {'file': 'pot/work.png', 'size': [17, 19], 'frames': 4, 'levels': [*LEVELS]},
    'teaGlass': {'file': 'brand/tea-glass-{0-5}.png', 'size': [16, 24]}}
  with open(os.path.join(OUT, 'manifest.json'), 'w') as file:
    json.dump(manifest, file, indent=2)

if __name__ == '__main__': main()
