import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

function luminance(hex) {
  const [r, g, b] = [1, 3, 5]
    .map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function ratio(a, b) {
  const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (high + 0.05) / (low + 0.05);
}

/** The colors a rule of the tokens gives. */
function block(css, selector) {
  const from = css.indexOf(selector + " {");
  assert.notEqual(from, -1, `the tokens have no ${selector} block`);
  const body = css.slice(from, css.indexOf("}", from));
  return Object.fromEntries(
    [...body.matchAll(/(--[\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)].map((m) => [
      m[1],
      m[2].toLowerCase(),
    ]),
  );
}
// The colors of src/ui/tokens.css. Text needs 4.5:1, the edges of what a person
// uses 3:1. In dark, what lies on something else differs from it by at least
// 1.18:1.
const chai = readFileSync(
  new URL("../src/ui/tokens.css", import.meta.url),
  "utf8",
);
const chaiLight = block(chai, ":root");
const chaiThemes = {
  light: chaiLight,
  dark: { ...chaiLight, ...block(chai, '[data-theme="dark"]') },
};
const PAPERS = ["--page", "--paper", "--field", "--lift", "--note"];
const CHAI_PAIRS = [
  ...PAPERS.flatMap((paper) => [
    ["--ink", paper, 4.5],
    ["--ink-soft", paper, 4.5],
    ["--ink-closed", paper, 4.5],
    ["--st-applied", paper, 4.5],
    ["--st-interview", paper, 4.5],
    ["--st-offer", paper, 4.5],
    ["--st-closed", paper, 4.5],
    ["--pen", paper, 3],
    ["--focus", paper, 3],
  ]),
  ["--ink", "--sky", 4.5],
  ["--ink-soft", "--sky", 4.5],
  ["--focus", "--sky", 3],
  // The main button.
  ["--paper", "--ink", 4.5],
  // The header, the slip and the current place in them.
  ["--on-bar", "--bar", 4.5],
  ["--lamp", "--bar", 4.5],
  ["--on-lamp", "--lamp", 4.5],
  ["--on-lamp", "--pad-applied", 4.5],
  ["--on-lamp", "--pad-interview", 4.5],
  ["--on-lamp", "--pad-offer", 4.5],
  ["--on-lamp", "--pad-closed", 4.5],
  ["--lamp", "--dusk", 3],
  ["--match", "--paper", 3],
  ["--tick", "--paper", 3],
  ["--tick", "--field", 3],
];
const CHAI_LAYERS = [
  ["--page", "--bar"],
  ["--paper", "--page"],
  ["--paper", "--dusk"],
  ["--field", "--paper"],
  ["--field", "--lift"],
  ["--sky", "--paper"],
  ["--note", "--paper"],
  ["--note", "--page"],
  ["--note", "--dusk"],
  ["--lift", "--paper"],
  ["--lift", "--page"],
  ["--lift", "--dusk"],
];

for (const [theme, tokens] of Object.entries(chaiThemes))
  test(`the chai tokens keep their contrast in ${theme}`, () => {
    const pairs = [
      ...CHAI_PAIRS,
      ...(theme === "dark" ? CHAI_LAYERS.map((pair) => [...pair, 1.18]) : []),
    ];
    assert.deepEqual(
      pairs
        .map(([a, b, min]) => [a, b, min, ratio(tokens[a], tokens[b])])
        .filter(([, , min, value]) => !(value >= min))
        .map(([a, b, , value]) => `${a} on ${b} is ${value.toFixed(2)}:1`),
      [],
    );
  });
