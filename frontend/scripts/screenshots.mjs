// `npm run screenshots [-- --docs] [playwright options]`: run the screenshots
// project against the built dashboard. Without --docs the images of every screen
// (tests/screenshots.spec.ts) go to frontend/screenshots/, replacing the previous
// set; with --docs the pictures of the README and the social preview
// (tests/pictures.spec.ts) go to docs/images/. ffmpeg joins the moving one.
//
// The installed Playwright runs the tests (`npm ci` first): a Playwright that
// npx would download is another copy of the test runner, and the spec's
// `test.describe()` then fails with "did not expect test.describe() to be
// called here". The server serves frontend/dist, so the dashboard is built
// first when it is missing. The browser shows the application's PDFs in its
// own viewer, and the run fails without one (capture.mjs).
import { spawnSync } from "node:child_process";
import { existsSync, rmSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const run = (command, args) => {
  const { error, status } = spawnSync(command, args, {
    cwd: root,
    stdio: "inherit",
  });
  if (error) console.error(`${command} did not start: ${error.message}`);
  return status ?? 1;
};

if (!existsSync(new URL("../node_modules/@playwright/test", import.meta.url))) {
  console.error(
    "Playwright is not installed. Run `npm ci` in frontend/ first.",
  );
  process.exit(2);
}
if (!existsSync(new URL("../dist/index.html", import.meta.url))) {
  const built = run("npm", ["run", "build"]);
  if (built) process.exit(built);
}

const args = process.argv.slice(2);
const docs = args.includes("--docs");
rmSync(
  new URL(docs ? "../screenshots/tour" : "../screenshots", import.meta.url),
  {
    recursive: true,
    force: true,
  },
);
const failed = run("npx", [
  "--no-install",
  "playwright",
  "test",
  "--project=screenshots",
  docs ? "pictures.spec.ts" : "screenshots.spec.ts",
  ...args.filter((arg) => arg !== "--docs"),
]);
process.exit(failed || (docs ? joinTour() : 0));

/** Join the frames of the tour, each shown for its seconds. */
function joinTour() {
  const seconds = [2.5, 3.5, 1.5, 3, 1.5, 3];
  const list = seconds.map((time, i) => `file ${i + 1}.png\nduration ${time}`);
  writeFileSync(
    new URL("../screenshots/tour/frames.txt", import.meta.url),
    list.join("\n"),
  );
  // One palette for all frames and no dither keep the flat colors and the size.
  return run("ffmpeg", [
    ..."-loglevel error -y -f concat -i screenshots/tour/frames.txt".split(" "),
    "-filter_complex",
    "split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=none:diff_mode=rectangle",
    ..."-fps_mode passthrough -final_delay 300".split(" "),
    "../docs/images/tour.gif",
  ]);
}
