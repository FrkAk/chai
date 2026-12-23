"""Fails if any building breaks .claude/rules/design/ART-RULES.md. Run after every art change."""
import json
import os
import sys

import pixelkit as k
from PIL import Image

A = k._h
SHARED = [k.INK, k.LIT, k.OFF, k.SNOW, k.GLOW, k.WOOD, k.WOOD_D, k.SHUT, k.SHUT_D, k.SNOW_D, k.RED, k.BLUE, k.GREEN, k.PAPER, k.TEA, k.TEA_L, k.TIN, k.TIN_D, k.PATINA, k.PATINA_L, k.PATINA_D, k.TILE, k.TILE_L, k.TILE_D, '#C98A5C', k.FACE[0],
          '#86A4C0', '#F07068', '#B4532E', '#D5744A', '#8F3B1C']
PALETTE = {A(c) for c in SHARED} | {A(c) for ramp in k.RAMP.values() for c in ramp}
bad = []
def load(t, s, theme='day'): return Image.open(os.path.join(k.OUT, f'buildings/{t}-{s}-{theme}.png')).convert('RGBA')
def pixels(i):
  b = i.tobytes(); return [tuple(b[j:j+4]) for j in range(0, len(b), 4)]
def lit(i): return sum(1 for p in pixels(i) if p[3] and p[:3] == A(k.LIT))
def check(t, s):
  n = f'{t}-{s}'; i = load(t, s); px = pixels(i); w, h = i.size
  if (w, h) != (60, k.H): bad.append(f'{n}: size {w}x{h}, must be 60x{k.H}')
  if any(p[3] not in (0, 255) for p in px): bad.append(f'{n}: soft edges, pixels must be fully on or off')
  if s != 'closed':
    extra = {'#{:02X}{:02X}{:02X}'.format(*p[:3]) for p in px if p[3]} - {'#{:02X}{:02X}{:02X}'.format(*c) for c in PALETTE}
    if extra: bad.append(f'{n}: colors outside the palette {sorted(extra)}')
  if not any(px[(k.GROUND-1)*w+x][3] for x in range(w)): bad.append(f'{n}: does not stand on the ground line')
  if any(px[y*w+x][3] for y in range(k.GROUND+3, h) for x in range(w)): bad.append(f'{n}: hangs below the pavement')
  if sum(p[:3] == A(k.INK) and p[3] > 0 for p in px) < 80: bad.append(f'{n}: ink outline missing')
  if load(t, s, 'dawn').size != i.size: bad.append(f'{n}: dawn version missing or wrong size')
for t in k.TYPES:
  for s in k.STATES: check(t, s)
  L = {s: lit(load(t, s)) for s in k.STATES}
  if not (L['draft'] <= 4 and L['closed'] <= 4 and L['draft'] < L['ready'] < L['applied'] < L['interview'] <= L['offer'] and L['accepted'] > L['applied']):
    bad.append(f'{t}: light must grow draft < ready < applied < interview <= offer, and closed must be dark {L}')
check('teahouse', 'open'); check('plot', 'saved')
for t in k.TYPES+['teahouse']:             # films: 4 frames, and the first is the still picture
  for s in (k.STATES if t != 'teahouse' else ['open']):
    if t != 'teahouse' and not k.moves(t, s): continue
    for th in ('dawn', 'day'):
      m = Image.open(os.path.join(k.OUT, f'motion/{t}-{s}-{th}.png')).convert('RGBA')
      if m.size != (240, k.H): bad.append(f'motion {t}-{s}: size {m.size}, must be 240x{k.H}'); continue
      if m.crop((0, 0, 60, k.H)).tobytes() != load(t, s, th).tobytes(): bad.append(f'motion {t}-{s}-{th}: frame 0 is not the still picture')
      if len({m.crop((60*f, 0, 60*f+60, k.H)).tobytes() for f in range(4)}) < 2: bad.append(f'motion {t}-{s}: nothing moves')
def stands(i, x, y, cols, missing=0):
  "Whether something is there in row y, under the feet of a cat."
  return sum(not i.getpixel((x+c, y))[3] for c in cols) <= missing
with open(os.path.join(k.OUT, 'manifest.json')) as file:
  cats = json.load(file)['cats']
for t, spots in cats['spots'].items():     # no cat floats, and each one looks out of a pane
  for s in {'teahouse': ['open'], 'plot': ['saved']}.get(t, k.STATES):
    i = load(t, s)
    for y, *xs in spots.get('roof', []):      # two columns of air between battlements are no hole
      if not all(stands(i, x, y+1, range(4, 13), 2) for x in xs): bad.append(f'{t}-{s}: a cat floats over the roof at row {y}')
    for x, y in spots.get('over', []):
      edge = s == 'offer' or all(i.getpixel((x+c, y)) != i.getpixel((x+c, y-1)) for c in range(2, 11))      # a frame begins below the wall. In an offer the bunting hangs there
      if not edge or not all(stands(i, x, y-j, range(1, 14)) for j in range(5)): bad.append(f'{t}-{s}: a cat floats above a window at {x}, {y}')
    for x, y in spots.get('window', []):
      if i.getpixel((x-1, y+9))[:3] != A(k.INK): bad.append(f'{t}-{s}: no window at {x}, {y}')
hills = Image.open(os.path.join(k.OUT, 'scene/background-day.png')).convert('RGB')
for x, y in cats['hills']:
  row = lambda j, x=x, y=y: {hills.getpixel(((x+c) % 360, y+j)) for c in range(5, 13)}
  snow = A(k.SNOW)                         # on the snow of a hill, with its green below, or on a peak, with the sky behind
  if not (snow in row(0) and row(3) == {A('#8FC3C4')} or row(1) == {snow} and row(-1) & k.SKY): bad.append(f'a cat floats over the hills at {x}, {y}')
print('\n'.join(bad) if bad else f'All good: {len(k.TYPES)} buildings, {len(k.STATES)} states each.')
sys.exit(1 if bad else 0)
