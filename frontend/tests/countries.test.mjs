import { test } from "node:test";
import assert from "node:assert/strict";
// Node strips the types of the source files; this module has no React.
const { countries, countryCode, countryIn } =
  await import("../src/ui/countries.ts");

test("every country is on offer once, and nothing that is none", () => {
  const all = countries();
  const codes = all.map(([code]) => code);
  assert.equal(codes.length, 249);
  assert.equal(new Set(codes).size, 249);
  // The European Union, Kosovo without a code of its own, and an old code.
  for (const none of ["EU", "XK", "DD", "UK"])
    assert.ok(!codes.includes(none), none);
  assert.deepEqual(all[0], ["AF", "Afghanistan"]);
  assert.ok(all.some(([code, name]) => code === "DE" && name === "Germany"));
});

test("a country is found by its name in English or German", () => {
  for (const [name, code] of [
    ["Germany", "DE"],
    [" österreich ", "AT"],
    ["Osterreich", "AT"],
    ["UK", "GB"],
    ["Beispielheim", undefined],
  ])
    assert.equal(countryCode(name), code, name);
});

test("a text offers a country only when it names exactly one", () => {
  for (const [text, code] of [
    ["Munich, or remote in Europe", "DE"],
    ["80331 Munich, Germany", "DE"],
    ["D-10115 Berlin", "DE"],
    ["Köln", "DE"],
    ["Graz", "AT"],
    ["Leeds, UK", "GB"],
    ["Munich, Bavaria, Germany", "DE"],
    ["Munich or Zurich", ""],
    ["Munich, North Dakota", ""],
    ["Atlanta, Georgia", ""],
    ["remote", ""],
    ["Beispielheim", ""],
    ["", ""],
  ])
    assert.equal(countryIn([text]), code, text);
  // The address of the home comes before the place they want to work.
  assert.equal(countryIn(["Graz", "Munich"]), "AT");
  assert.equal(countryIn(["Beispielheim", "Munich"]), "DE");
});
