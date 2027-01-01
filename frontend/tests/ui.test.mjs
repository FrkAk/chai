import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
// Node strips the types of these modules; they import no React.
const {
  ago,
  formatDay,
  formatFull,
  formatNumber,
  formatTime,
  named,
  plural,
  EMPTY,
} = await import("../src/ui/format.ts");
const { listIndex, cycleIndex, typeahead, isTyping, plainKey } =
  await import("../src/ui/keys.ts");

const { jobBlocks } = await import("../src/ui/jobBlocks.ts");
const { marksIn, piecesOf } = await import("../src/ui/quoted.ts");

const NOW = new Date(2026, 10, 14, 15, 0);
const before = (ms) => new Date(NOW.getTime() - ms);
const MIN = 60_000,
  HOUR = 60 * MIN;

test("past moments are relative within a week, then a day", () => {
  assert.equal(ago(before(20_000), NOW), "just now");
  assert.equal(ago(before(25 * MIN), NOW), "25m ago");
  assert.equal(ago(before(3 * HOUR), NOW), "3h ago");
  assert.equal(ago(new Date(2026, 10, 13, 22), NOW), "yesterday");
  assert.equal(ago(new Date(2026, 10, 10, 9), NOW), "4d ago");
  assert.equal(ago(new Date(2026, 10, 7, 9), NOW), "on 7 Nov");
  assert.equal(ago(new Date(2025, 11, 30), NOW), "on 30 Dec 2025");
});

test("dates accept ISO strings, never show them, and mark invalid ones", () => {
  assert.equal(formatDay("2026-11-13T10:00:00", NOW), "13 Nov");
  // A date-only value is that local day, in every time zone.
  assert.equal(formatDay("2026-12-14", NOW), "14 Dec");
  assert.equal(formatDay("not a date", NOW), EMPTY);
  assert.equal(
    formatFull(new Date(2026, 10, 13, 14, 5)),
    "Fri 13 Nov 2026, 14:05",
  );
  assert.equal(formatFull("2026-11-13"), "Fri 13 Nov 2026");
  assert.equal(formatTime(new Date(2026, 10, 13, 9, 5)), "09:05");
});

test("a count reads with its noun, in the one number format", () => {
  assert.equal(plural(1, "job"), "1 job");
  assert.equal(plural(0, "job"), "0 jobs");
  assert.equal(plural(2, "entry", "entries"), "2 entries");
  assert.equal(plural(12500, "job"), "12,500 jobs");
});

test("numbers group thousands", () => {
  assert.equal(formatNumber(25000), "25,000");
  assert.equal(formatNumber(null), EMPTY);
});

test("names in a sentence: all of a few, and how many more of many", () => {
  assert.equal(named(["A"]), "A");
  assert.equal(named(["A", "B"]), "A and B");
  assert.equal(named(["A", "B", "C"]), "A, B and C");
  assert.equal(named(["A", "B", "C", "D", "E"]), "A, B and 3 more");
  assert.equal(named(["A", "B", "C", "D"], 3), "A, B, C and D");
  assert.equal(named(["A", "B", "C", "D", "E"], 3), "A, B, C and 2 more");
});

test("lists move with j/k and the arrows, stop at the ends, and jump", () => {
  assert.equal(listIndex("j", 0, 3), 1);
  assert.equal(listIndex("ArrowDown", 2, 3), 2);
  assert.equal(listIndex("k", 0, 3), 0);
  assert.equal(listIndex("ArrowUp", 2, 3), 1);
  assert.equal(listIndex("Home", 2, 3), 0);
  assert.equal(listIndex("End", 0, 3), 2);
  assert.equal(listIndex("j", -1, 3), 0);
  assert.equal(listIndex("x", 0, 3), null);
  assert.equal(listIndex("j", 0, 0), null);
});

test("menus and tabs wrap around; typeahead finds the next match", () => {
  assert.equal(cycleIndex("ArrowDown", 2, 3), 0);
  assert.equal(cycleIndex("ArrowUp", 0, 3), 2);
  assert.equal(cycleIndex("ArrowRight", 1, 3, "horizontal"), 2);
  assert.equal(cycleIndex("ArrowDown", 1, 3, "horizontal"), null);
  assert.equal(cycleIndex("ArrowUp", -1, 3), 2);
  const labels = ["Open posting", "Add note", "Copy link", "Archive"];
  assert.equal(typeahead(labels, "a", 0), 1);
  assert.equal(typeahead(labels, "a", 1), 3);
  assert.equal(typeahead(labels, "A", 3), 1);
  assert.equal(typeahead(labels, "z", 0), -1);
});

test("shortcuts stay out of text fields and modifier chords", () => {
  const input = (type) => ({ tagName: "INPUT", type });
  assert.equal(isTyping(input("text")), true);
  assert.equal(isTyping(input("checkbox")), false);
  assert.equal(isTyping({ tagName: "TEXTAREA" }), true);
  assert.equal(isTyping({ tagName: "DIV", isContentEditable: true }), true);
  assert.equal(isTyping({ tagName: "BUTTON" }), false);
  const press = (key, extra = {}) => ({
    key,
    metaKey: false,
    ctrlKey: false,
    altKey: false,
    target: { tagName: "BUTTON" },
    ...extra,
  });
  assert.equal(plainKey(press("s")), "s");
  assert.equal(plainKey(press("s", { metaKey: true })), null);
  assert.equal(plainKey(press("s", { target: input("search") })), null);
});

// A color means something, so it is written in the tokens only.
function files(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) =>
    entry.isDirectory()
      ? files(join(dir, entry.name))
      : [join(dir, entry.name)],
  );
}
const SRC = new URL("../src/", import.meta.url).pathname;

test("script imports without an extension are unique on case-insensitive disks", () => {
  const modules = new Map();
  const conflicts = [];
  for (const file of files(SRC)) {
    const path = file.slice(SRC.length);
    const name = path.replace(/\.[cm]?[jt]sx?$/i, "");
    if (name === path) continue;
    const key = name.toLowerCase();
    if (modules.has(key)) conflicts.push([modules.get(key), path]);
    modules.set(key, path);
  }
  assert.deepEqual(conflicts, []);
});

test("src has no hex color outside tokens.css", () => {
  const found = [];
  for (const file of files(SRC)) {
    if (file.endsWith("schema.d.ts")) continue;
    if (!/\.(css|tsx?)$/.test(file) || file.endsWith("tokens.css")) continue;
    const text = readFileSync(file, "utf8");
    for (const match of text.matchAll(/(?<![\w&])#[0-9a-fA-F]{3,8}\b/g))
      found.push(`${file.slice(SRC.length)}: ${match[0]}`);
  }
  assert.deepEqual(found, []);
});

// The stylesheets of the look, in the order all.css loads them.
const ALL = readFileSync(join(SRC, "ui/all.css"), "utf8");
const LOADED = [...ALL.matchAll(/^@import "\.\/(.+)";$/gm)].map(
  (match) => match[1],
);

test("the look: square, no small text, four weights, a phone last", () => {
  assert.equal(LOADED.at(-1), "narrow.css");
  for (const file of files(SRC)) {
    if (!file.endsWith(".css")) continue;
    if (file.endsWith("tokens.css") || /\/(all|fonts)\.css$/.test(file))
      continue;
    const text = readFileSync(file, "utf8");
    assert.match(text, /^@layer (ui|screens) \{/m, file);
    for (const [rule, size] of text.matchAll(/font(?:-size)?:[^;]*?(\d+)px/g))
      assert.ok(size >= 16, `${file}: ${rule}`);
    assert.doesNotMatch(
      text,
      /font(-weight)?:\s(?!\s*[4578]00\b)\s*\d{3}\b/,
      file,
    );
    // Radio buttons are round, nothing else is.
    assert.doesNotMatch(text, /radius: (?!0;|50%;)/, file);
    assert.doesNotMatch(text, /blur\(|filter:/, file);
  }
});

test("no rgb() or hsl() color outside tokens.css", () => {
  for (const file of files(SRC))
    if (file.endsWith(".css") && !/\/(tokens|fonts)\.css$/.test(file))
      assert.doesNotMatch(
        readFileSync(file, "utf8"),
        /\b(rgba?|hsla?)\(/,
        file,
      );
});

test("an address names the host that chai opens, or none", async () => {
  const { cleanAddress, hostOf } = await import("../src/ui/host.ts");
  const list = new URL("addresses.json", import.meta.url);
  for (const { url, host, kept } of JSON.parse(readFileSync(list, "utf8"))) {
    assert.equal(hostOf(url), host, JSON.stringify(url));
    if (kept) assert.equal(cleanAddress(url), kept);
  }
});

/** The words that are marked in a text, each with its quote. */
const marked = (text, quotes, kind = () => "no") =>
  marksIn(
    text,
    quotes.map((quote) => ({ quote, kind: kind(quote) })),
  ).map(({ from, to, mark }) => [text.slice(from, to), mark.quote]);

test("the words somebody quotes are found in an ad, whatever their spaces", () => {
  const quote = "work (mostly) at night.";
  assert.deepEqual(
    marked("You work (mostly)\n at night. Rest.", [
      quote,
      "not in the ad",
      " ",
    ]),
    [["work (mostly)\n at night.", quote]],
  );
  assert.deepEqual(marked("All of it", []), []);
});

test("a quote is found as whole words, in another case only without its own", () => {
  const found = (text, ...quotes) =>
    marked(text, quotes).map(([, quote]) => quote);
  assert.deepEqual(found("Google, Go. Mongo", "Go"), ["Go"]);
  assert.deepEqual(found("C++, C# and C", "C"), ["C"]);
  assert.deepEqual(found("Überblick, Blick, blick", "Blick"), ["Blick"]);
  assert.deepEqual(marked("Überblick, Blick", ["blick"]), [["Blick", "blick"]]);
  assert.deepEqual(found("SQL and Go, SQL", "SQL", "SQL and Go"), [
    "SQL and Go",
    "SQL",
    "SQL",
  ]);
  assert.deepEqual(found("1,000 or 1  000", "1,000", "1 000"), [
    "1,000",
    "1 000",
  ]);
});

/** The pieces of a text, each with the lane and the kind of its marks; "[" is a start, "]" an end. */
const cut = (text, ...marks) =>
  piecesOf(
    marksIn(
      text,
      marks.map(([kind, quote]) => ({ quote, kind })),
    ),
    { from: 0, to: text.length },
  ).map(({ from, to, on }) =>
    [
      text.slice(from, to),
      ...on.map(
        ({ mark, lane, starts, ends }) =>
          `${lane}${starts ? "[" : ""}${mark.kind}${ends ? "]" : ""}`,
      ),
    ].join("|"),
  );

test("points whose words overlap all show, with a line for each kind", () => {
  const text = "Use Python and Go, or Rust.";
  assert.deepEqual(cut(text), [text]);
  // One around the other, and two that start together.
  assert.deepEqual(cut(text, ["no", "Go"], ["yes", "Python and Go"]), [
    "Use ",
    "Python and |0[yes",
    "Go|0yes]|1[no]",
    ", or Rust.",
  ]);
  assert.deepEqual(cut(text, ["no", "Python"], ["partly", "Python and Go"]), [
    "Use ",
    "Python|0[partly|1[no]",
    " and Go|0partly]",
    ", or Rust.",
  ]);
  // Half over each other: the second one keeps its line where it is alone.
  assert.deepEqual(cut(text, ["yes", "Python and Go"], ["no", "Go, or Rust"]), [
    "Use ",
    "Python and |0[yes",
    "Go|0yes]|1[no",
    ", or Rust|1no]",
    ".",
  ]);
  // Two of a kind share a line, and the next mark begins again at the first one.
  assert.deepEqual(
    cut(text, ["yes", "Python and"], ["yes", "and Go"], ["no", "Rust"]),
    [
      "Use ",
      "Python |0[yes",
      "and|0yes]|0[yes",
      " Go|0yes]",
      ", or ",
      "Rust|0[no]",
      ".",
    ],
  );
  // The same words can be two points.
  assert.deepEqual(cut("Go", ["yes", "Go"], ["no", "Go"]), ["Go|0[yes]|1[no]"]);
});

test("many marks in one paragraph do not hold up the page", () => {
  const text = "Go and SQL, ".repeat(8_000);
  const start = performance.now();
  assert.equal(cut(text, ["yes", "Go and SQL"], ["no", "SQL"]).length, 24_000);
  assert.ok(performance.now() - start < 2000);
});

/** An ad in short: "# " starts a heading, "- " an item, "| " a line close to the one above. */
const drawn = (ad) =>
  jobBlocks(ad).flatMap(({ kind, parts, close }) => {
    const start = { heading: "# ", list: "- ", paragraph: close ? "| " : "" };
    return parts.map(({ from, to }) => start[kind] + ad.slice(from, to));
  });

test("an ad keeps its headings, paragraphs and lists", () => {
  assert.deepEqual(
    drawn(
      "Build reliable services.\n\nWhat you will do\n\n- Own the pipelines\n- Work with analysts\n\nWhat we look for:\n\n- Kubernetes\n- Databricks\n\n🚀 What do we offer?\n\nA yearly budget.",
    ),
    [
      "Build reliable services.",
      "# What you will do",
      "- Own the pipelines",
      "- Work with analysts",
      "# What we look for",
      "- Kubernetes",
      "- Databricks",
      "# 🚀 What do we offer?",
      "A yearly budget.",
    ],
  );
  assert.deepEqual(
    drawn(
      "Responsibilities\nDesign practical APIs.\n* Own the pipelines\n  and their tests\n\n## What we offer\n**Budget:**\nA yearly one.",
    ),
    [
      "# Responsibilities",
      "| Design practical APIs.",
      "- Own the pipelines\n  and their tests",
      "# What we offer",
      "# Budget",
      "| A yearly one.",
    ],
  );
  assert.deepEqual(drawn("Short role"), ["Short role"]);
});

test("the signs of a marked heading go, and C# keeps its own", () => {
  assert.deepEqual(
    drawn("# Senior developer C#\nWe write F#.\n## Your work ##\nTools."),
    ["# Senior developer C#", "| We write F#.", "# Your work", "| Tools."],
  );
});

test("many blanks after the sign of a heading do not hold up the page", () => {
  const ad = `# ${"\ufeff".repeat(20_000)}${"a".repeat(120)}`;
  const start = performance.now();
  assert.equal(jobBlocks(ad).length, 1);
  assert.ok(performance.now() - start < 1000);
});

test("an ad without empty lines and list marks gets no wrong heading", () => {
  assert.deepEqual(
    drawn(
      "What we look for:\nFamiliarity with CI/CD\nDocumentation skills.\nTravel to customers 20% of the time\nNorthwind Certification\nAbout Northwind\nNorthwind moves the freight data of forty ports, and more than two hundred people work here.",
    ),
    [
      "# What we look for",
      "| Familiarity with CI/CD",
      "| Documentation skills.",
      "| Travel to customers 20% of the time",
      "| Northwind Certification",
      "| About Northwind",
      "| Northwind moves the freight data of forty ports, and more than two hundred people work here.",
    ],
  );
});

test("a heading that no item looks like may have a figure or stand by a short line", () => {
  for (const name of [
    "5 reasons to join",
    "5 gute Gründe für uns",
    "What you bring to the team in 2027",
    "Was dich 2027 erwartet",
  ])
    for (const ad of [
      `${name}\n\n- Free coffee\n- Parking`,
      `${name}:\n- Free coffee`,
      `Our team\n\n${name}\n\nWe build tools.`,
    ])
      assert.ok(drawn(ad).includes(`# ${name}`), ad);
  assert.equal(
    drawn("Our team\n\n5 reasons to join\n\nWe build tools.")[0],
    "# Our team",
  );
  assert.deepEqual(
    drawn("Was wir bieten\n\nHomeoffice\n\nParkplatz\n\nWir freuen uns."),
    ["# Was wir bieten", "Homeoffice", "Parkplatz", "Wir freuen uns."],
  );
});

test("short lines that name nothing below them are no headings", () => {
  for (const ad of [
    "3 years of Python\n\n- Docker\n- SQL",
    "20% of the time\n\n- Docker\n- SQL",
    "Python 3\n\n- Docker\n- SQL",
    "Was responsible for 3 projects\n\n- Docker\n- SQL",
    "What is 3 times 4?\n\nWhat is 5 times 6?\n\nWe build tools.",
    "Free coffee\n5 reasons to join\nParking",
    "Kontakt\n\nDeniz Kaya\n\nWe build tools.",
    "Python\n\nSQL\n\nDocker\n\nWe work in Zurich.",
    "Munich, Germany\n\nWe build tools.",
    "Start: 1 January\n\nWe build tools.",
    "We build tools.\n\nYour Northwind team",
    "We build tools.\n\nNorthwind GmbH\nHafenstr. 1\n80331 Munich",
    "Working knowledge of a cloud (AWS, Azure, GCP)\n\nWe build tools.",
    "You run APIs\nfor measurement data.",
    "We offer:\n\nfree coffee",
  ])
    assert.ok(!drawn(ad).some((line) => line.startsWith("# ")), ad);
});

/** What is marked in each block and item of an ad. */
const markedIn = (ad, quote) => {
  const [mark] = marksIn(ad, [{ quote, kind: "yes" }]);
  return jobBlocks(ad)
    .flatMap(({ parts }) => parts)
    .map(({ from, to }) =>
      mark ? ad.slice(Math.max(from, mark.from), Math.min(to, mark.to)) : "",
    );
};

test("a quote over several items of an ad is marked in each of them", () => {
  const ad =
    "Go is our language.\n\nYour work\n\n- Write code in Python\n- Go\n- Own the architecture\n\nGo on.";
  const lines = ["Write code in Python", "Go", "Own the architecture"];
  for (const quote of [
    "Write code in Python Go Own the architecture",
    "- Write code in Python\n- Go\n- Own the architecture",
    "- Write code in Python - Go - Own the architecture",
  ])
    assert.deepEqual(markedIn(ad, quote), ["", "", ...lines, ""]);
  for (const sign of "*•–·▪◦●‣") {
    const signed = ad.replaceAll("- ", `${sign} `);
    for (const quote of [
      lines.join(" "),
      lines.join(` ${sign} `),
      lines.map((line) => `${sign} ${line}`).join("\n"),
    ])
      assert.deepEqual(markedIn(signed, quote), ["", "", ...lines, ""], sign);
  }
  assert.deepEqual(markedIn(ad, "Your work Write code"), [
    "",
    "Your work",
    "Write code",
    "",
    "",
    "",
  ]);
});

test("two quotes that differ in a list sign keep what each of them says", () => {
  const quotes = [
    ["Python ● SQL", "yes"],
    ["Python SQL", "no"],
  ].map(([quote, kind]) => ({ quote, kind }));
  for (const marks of [quotes, quotes.toReversed()]) {
    const kinds = (ad) => marksIn(ad, marks).map(({ mark }) => mark.kind);
    assert.deepEqual(kinds("● Python\n● SQL\n\nPython SQL"), ["yes", "no"]);
    assert.deepEqual(kinds("▪ Python\n▪ SQL"), ["no"]);
  }
});

test("a quote over a line end is marked with its “not”, or not at all", () => {
  const quote = "Fluent German is not needed";
  for (const [ad, ...marks] of [
    ["Fluent German is\nnot needed for this.", "Fluent German is\nnot needed"],
    ["Fluent German is\n\nnot needed here.", "Fluent German is", "not needed"],
    ["- Fluent German is\r\n  not needed", "Fluent German is\r\n  not needed"],
    ["Fluent German is\nalways needed.", ""],
  ])
    assert.deepEqual(markedIn(ad, quote), marks);
  // A dash inside a line is a part of its words.
  assert.deepEqual(markedIn("We ask for 1 - 2 years.", "1 2 years"), [""]);
});
