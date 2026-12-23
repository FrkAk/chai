import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";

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
