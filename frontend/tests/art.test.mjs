import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
// Node strips the types of this module.
const { BUILDINGS, FILMS, SCENES, STATES, ...art } =
  await import("../src/ui/art.ts");
const { WALKERS } = await import("../src/ui/look.ts");
const { COATS } = await import("../src/ui/cats.ts");
const { POSES } = await import("../src/screens/street/cats.ts");
const { LEVELS } = await import("../src/shell/plan.ts");
const { HILLS, SPOTS } = await import("../src/screens/street/spots.ts");

// The art as the dashboard serves it (scripts/art/check_art.py compares it with what draws it).
const ART = new URL("../public/assets/art/", import.meta.url);
const manifest = JSON.parse(readFileSync(new URL("manifest.json", ART)));
const LIGHTS = ["dawn", "day"];

/** The addresses of a folder's pictures, sorted. */
function files(folder) {
  return readdirSync(new URL(folder, ART))
    .map((name) => `/assets/art/${folder}/${name}`)
    .sort();
}

const places = BUILDINGS.flatMap((type) =>
  STATES.map((state) => [type, state]),
);

test("the names in art.ts are those of the manifest", () => {
  assert.deepEqual(BUILDINGS, manifest.types);
  assert.deepEqual(STATES, manifest.states);
  assert.deepEqual(LIGHTS, manifest.themes);
  assert.deepEqual(
    [...SCENES].sort(),
    ["background", ...Object.keys(manifest.scenery)].sort(),
  );
  assert.deepEqual(
    [...FILMS].sort(),
    ["teahouse-open", ...Object.keys(manifest.motion.things)].sort(),
  );
});

test("the buildings that move are those of the manifest", () => {
  assert.deepEqual(
    places
      .filter(([type, state]) => art.moves(type, state))
      .map((place) => place.join("-")),
    manifest.motion.moves.filter((name) => name !== "teahouse-open"),
  );
});

test("the cats, their poses and their places are those of the manifest", () => {
  const { coats, poses, spots, hills } = manifest.cats;
  assert.deepEqual([COATS, POSES], [coats, poses]);
  assert.deepEqual(SPOTS, spots);
  assert.deepEqual(HILLS, hills);
});

test("the people and the doors they stand at are those of the manifest", () => {
  const { names, doors } = manifest.people;
  assert.deepEqual(WALKERS, names);
  const css = readFileSync(
    new URL("../src/ui/street.css", import.meta.url),
    "utf8",
  );
  const rules = [...css.matchAll(/^ *\.at-door([^{]*)\{\s*--door: (\d+);/gm)];
  for (const type of BUILDINGS) {
    const [, , door] =
      rules.find(([, names]) => names.includes(`.${type}`)) ?? rules[0];
    assert.equal(Number(door), doors[type], type);
  }
});

test("the pot of the header has the levels of the manifest and names its pictures", () => {
  assert.deepEqual(LEVELS, manifest.pot.levels);
  const read = (path) =>
    readFileSync(new URL(`../src/${path}`, import.meta.url), "utf8");
  const code = read("shell/AiNow.tsx") + read("ui/frame.css");
  for (const file of files("pot"))
    assert.ok(
      code.includes(file) || /\/(work|rest)\.png$/.test(file),
      `${file} is shown`,
    );
});

test("art.ts names every picture of buildings, scene and motion", () => {
  const paths = (draw) => LIGHTS.flatMap(draw).sort();
  assert.deepEqual(
    paths((light) => [
      art.teahouse(light),
      art.plot(light),
      ...places.map(([type, state]) => art.building(type, state, light)),
    ]),
    files("buildings"),
  );
  assert.deepEqual(
    paths((light) => SCENES.map((name) => art.scene(name, light))),
    files("scene"),
  );
  assert.deepEqual(
    paths((light) =>
      [
        ...FILMS,
        ...places
          .filter(([type, state]) => art.moves(type, state))
          .map((place) => place.join("-")),
      ]
        .map((name) => art.film(name, light))
        .concat(COATS.map((coat) => art.film(`cat-${coat}`, light)))
        .concat(WALKERS.map((who) => art.person(who, light))),
    ),
    // The snow is a background of the stylesheet, not a film.
    files("motion").filter((path) => !path.includes("/snow-")),
  );
});

test("the tokens name every wallpaper", () => {
  const css = readFileSync(
    new URL("../src/ui/tokens.css", import.meta.url),
    "utf8",
  );
  const named = [...css.matchAll(/url\("?([^")]+)"?\)/g)].map((m) => m[1]);
  assert.deepEqual([...new Set(named)].sort(), files("wall"));
});

test("the icons for the tab and the home screen are pictures of the brand", () => {
  const page = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  const icons = [...page.matchAll(/rel="[^"]*icon"\s+href="([^"]+)"/g)];
  assert.equal(icons.length, 2);
  for (const [, icon] of icons)
    assert.ok(
      files("brand").includes(icon.replace(/^\/public|\?inline$/g, "")),
      icon,
    );
});

test("the dashboard ships the licenses of its fonts", () => {
  const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
  for (const font of ["jersey-15", "schibsted-grotesk"])
    assert.equal(
      read(`../public/assets/${font}-license.txt`),
      read(`../src/ui/fonts/LICENSE-${font}.txt`),
    );
});
