import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { basename } from "node:path";

// A page's stylesheet stays loaded when the next page opens. What it says has
// to hold for its own page only; what holds for several belongs to src/ui.

const SCREENS = new URL("../src/screens/", import.meta.url);

/** The text of an area's files that end this way. */
const textOf = (area, ending) =>
  readdirSync(new URL(`${area}/`, SCREENS))
    .filter((name) => name.endsWith(ending))
    .map((name) => readFileSync(new URL(`${area}/${name}`, SCREENS), "utf8"))
    .join("\n");

/** The classes and data attributes that the parts of a page carry. */
function carried(source) {
  const names = new Set(
    [...source.matchAll(/\bdata-[a-z-]+/g)].map(([name]) => name),
  );
  for (const [, plain, computed] of source.matchAll(
    /className=(?:"([^"]*)"|\{([^}]*(?:\}[^}]*)?)\})/g,
  ))
    for (const words of plain !== undefined
      ? [plain]
      : [...computed.matchAll(/["`]([^"`]*)["`]/g)].map(([, text]) => text))
      for (const name of words.split(/[\s${}]+/)) names.add(name);
  return names;
}

/** Every single selector of a stylesheet. */
const selectorsOf = (css) =>
  [...css.replace(/\/\*[^]*?\*\//g, "").matchAll(/([^{};]+)\{/g)]
    .map(([, selector]) => selector.trim())
    .filter((selector) => !/^(@|from|to$|\d)/.test(selector))
    .flatMap((selector) => selector.split(/,(?![^(]*\))/));

test("a page's stylesheet changes no other page", () => {
  const areas = readdirSync(SCREENS);
  const parts = new Map(
    areas.map((area) => [area, carried(textOf(area, ".tsx"))]),
  );
  const wrong = areas.flatMap((area) => {
    const others = areas.filter((other) => other !== area);
    return selectorsOf(textOf(area, ".css"))
      .filter((selector) => {
        const names = [
          ...selector.matchAll(/\.([a-zA-Z][\w-]*)|\[(data-[a-z-]+)/g),
        ].map(([, name, attribute]) => name ?? attribute);
        return others.some((other) =>
          names.every((name) => parts.get(other).has(name)),
        );
      })
      .map((selector) => `${area}: ${selector.trim()}`);
  });
  assert.deepEqual(wrong, []);
});

test("job controls and page files avoid advertising filter names", () => {
  const src = new URL("../src/", import.meta.url);
  const advertising =
    /(?:^|[-_.])(ads?|advertisements?|banners?|sponsors?|promos?)(?:[-_.]|$)/i;
  const wrong = new Set();
  for (const file of readdirSync(src, { recursive: true })) {
    const name = basename(file).replace(/([a-z])([A-Z])/g, "$1-$2");
    if (advertising.test(name)) wrong.add(file);
    if (!/\.(css|tsx?)$/.test(file)) continue;
    const source = readFileSync(new URL(file, src), "utf8");
    for (const [, id] of source.matchAll(/\bid(?:=|: )"([\w-]+)"/g))
      if (advertising.test(id)) wrong.add(id);
    const names = file.endsWith(".css")
      ? selectorsOf(source).flatMap((selector) =>
          [...selector.matchAll(/[.#]([\w-]+)/g)].map((match) => match[1]),
        )
      : carried(source);
    for (const value of names) if (advertising.test(value)) wrong.add(value);
  }
  assert.deepEqual([...wrong], []);
});
