# The design of chai

The rules of the dashboard's design and the kit that draws its pictures.

| Path | What it is |
|---|---|
| [SOUL.md](../../.claude/rules/design/SOUL.md) | What chai is, what each object means, how it talks. **Wins over everything else** |
| [UI-RULES.md](../../.claude/rules/design/UI-RULES.md) | Type, color, parts, widths, dark |
| [ART-RULES.md](../../.claude/rules/design/ART-RULES.md) | How to draw something new |
| [MOTION.md](../../.claude/rules/design/MOTION.md) | Wallpaper, what moves, and when it must stop |
| [DARK.md](../../.claude/rules/design/DARK.md) | What changes in dark and what stays |
| `scripts/art/` | The kit that draws the art, and the check of its rules |

## Where the parts live

| The rules say | In the repository |
|---|---|
| `tokens.css` | `frontend/src/ui/tokens.css` |
| Shared parts and styles | `frontend/src/ui/` |
| `art/` | `frontend/public/assets/art/`, served as `/assets/art/`. `frontend/src/ui/art.ts` builds the paths |
| `fonts/` | `frontend/src/ui/fonts/`: Jersey 15 and Schibsted Grotesk, SIL Open Font License |

## Change a picture

Change `scripts/art/pixelkit.py`, never a PNG. From the repository's root:

```bash
uv run python scripts/art/pixelkit.py   # draws everything again
uv run python scripts/art/check_art.py  # the rules, and every pixel against the kit
```

For a new building, follow [the building checklist](../../.claude/rules/design/ART-RULES.md#adding-a-building).
