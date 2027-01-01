// Size budgets of the built dashboard. Reads the Vite manifest of
// `npm run build`, prints a table and exits with 1 when a budget is exceeded.
//
//   first screen   JavaScript needed to show the home screen       115 kB
//                  (React, Query and the shell included)
//   lazy chunk     JavaScript a screen or an overlay adds           30 kB
//   all JS         every script the dashboard can load             500 kB
//   stylesheet     every stylesheet of the dashboard together       28 kB
//   fonts          every file in src/ui/fonts                      180 kB
//   art            every picture in public/assets/art              310 kB
//   one picture    the largest picture                               8 kB
//
// React and TanStack Query alone weigh about 80 kB of the first screen. Its limit
// and the one of a lazy chunk protect loading time. The total of all JavaScript
// is no loading time, since a person loads only the pages they open: it leaves
// room for the features being added.
//
// Fonts and pictures count as files, not gzip: both are compressed already.
// A page loads only the pictures it shows.
//
// Sizes are gzip (level 9) in kB of 1000 bytes, as Vite reports them.
import { globSync, readFileSync, statSync } from "node:fs";
import { gzipSync } from "node:zlib";

const KB = 1000;
const BUDGET = {
  first: 115 * KB,
  later: 30 * KB,
  all: 500 * KB,
  css: 28 * KB,
  fonts: 180 * KB,
  art: 310 * KB,
  picture: 8 * KB,
};
const HOME = "src/screens/street/StreetPage.tsx";

const dist = new URL("../dist/", import.meta.url);
let manifest;
try {
  manifest = JSON.parse(
    readFileSync(new URL(".vite/manifest.json", dist), "utf8"),
  );
} catch {
  console.error("No build manifest. Run `npm run build` first.");
  process.exit(2);
}

const sizes = new Map();
function gzip(file) {
  if (!sizes.has(file))
    sizes.set(
      file,
      gzipSync(readFileSync(new URL(file, dist)), { level: 9 }).length,
    );
  return sizes.get(file);
}
/** A chunk and everything it imports statically, as manifest keys. */
function closure(key, seen = new Set()) {
  if (seen.has(key)) return seen;
  seen.add(key);
  for (const next of manifest[key].imports || []) closure(next, seen);
  return seen;
}
const scripts = (keys) =>
  [...keys].map((key) => manifest[key].file).filter((f) => f.endsWith(".js"));
const total = (files) => files.reduce((sum, file) => sum + gzip(file), 0);

const ENTRY = "index.html";
const entry = manifest[ENTRY]?.isEntry ? ENTRY : null;
if (!entry || !manifest[HOME]) {
  console.error(`The manifest has no entry or no ${HOME}.`);
  process.exit(2);
}
const first = closure(HOME, closure(entry));
const firstFiles = new Set(scripts(first));

const rows = [];
const add = (name, size, limit, note = "") =>
  rows.push({ name, size, limit, note, ok: size <= limit });

add("First screen JavaScript", total([...firstFiles]), BUDGET.first);
// The dashboard: the entry and every chunk it can load.
function reachable(key, seen = new Set()) {
  if (seen.has(key)) return seen;
  seen.add(key);
  const chunk = manifest[key];
  for (const next of [
    ...(chunk.imports || []),
    ...(chunk.dynamicImports || []),
  ])
    reachable(next, seen);
  return seen;
}
const dashboard = reachable(entry);
const screens = [...dashboard]
  .filter((key) => manifest[key].isDynamicEntry && key !== HOME)
  .sort();
for (const key of screens) {
  const own = scripts(closure(key)).filter((file) => !firstFiles.has(file));
  add(
    `Chunk ${key.replace(/^src\//, "").replace(/\.tsx?$/, "")}`,
    total(own),
    BUDGET.later,
  );
}
const everything = new Set(scripts(dashboard));
add(
  "All JavaScript",
  total([...everything]),
  BUDGET.all,
  `${everything.size} files`,
);
const styles = new Set(
  [...dashboard].flatMap((key) => manifest[key].css || []),
);
add("Stylesheet", total([...styles]), BUDGET.css, `${styles.size} files`);
/** The sizes of the files that match a pattern below the frontend folder. */
const fileSizes = (pattern) =>
  globSync(pattern, { cwd: new URL("../", import.meta.url).pathname }).map(
    (file) => statSync(new URL(`../${file}`, import.meta.url)).size,
  );
const sum = (numbers) => numbers.reduce((all, size) => all + size, 0);
const fonts = fileSizes("src/ui/fonts/*.woff2");
add("Fonts", sum(fonts), BUDGET.fonts, `${fonts.length} files, not gzip`);
const pictures = fileSizes("dist/assets/art/**/*.png");
add("Art", sum(pictures), BUDGET.art, `${pictures.length} files, not gzip`);
add("Largest picture", Math.max(...pictures), BUDGET.picture, "not gzip");

const kb = (bytes) => (bytes / KB).toFixed(2).padStart(7) + " kB";
const width = Math.max(...rows.map((row) => row.name.length));
console.log(`${"".padEnd(width)}      gzip      budget`);
for (const row of rows)
  console.log(
    `${row.name.padEnd(width)}  ${kb(row.size)}  ${kb(row.limit)}  ${
      row.ok ? "ok" : "OVER"
    }${row.note ? `  (${row.note})` : ""}`,
  );
const over = rows.filter((row) => !row.ok);
if (over.length) {
  console.error(
    `\n${over.length} budget${over.length > 1 ? "s" : ""} exceeded: ${over
      .map((row) => row.name)
      .join(", ")}.`,
  );
  process.exit(1);
}
