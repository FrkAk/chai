import { test } from "node:test";
import assert from "node:assert/strict";
// Node strips the types of the source files; this module has no React.
const languages = await import("../src/ui/languages.ts");

test("the languages on offer are one list, by name", () => {
  const codes = languages.LANGUAGES.map(([code]) => code);
  assert.deepEqual(codes, [
    "ar",
    "bn",
    "bg",
    "ca",
    "zh",
    "hr",
    "cs",
    "da",
    "nl",
    "en",
    "et",
    "tl",
    "fi",
    "fr",
    "de",
    "el",
    "he",
    "hi",
    "hu",
    "id",
    "it",
    "ja",
    "ko",
    "lv",
    "lt",
    "ms",
    "no",
    "fa",
    "pl",
    "pt",
    "ro",
    "ru",
    "sr",
    "sk",
    "sl",
    "es",
    "sw",
    "sv",
    "ta",
    "th",
    "tr",
    "uk",
    "ur",
    "vi",
  ]);
  const names = languages.LANGUAGES.map(([, name]) => name);
  assert.deepEqual(names, [...names].sort());
});

test("any other language is recorded by its name or its code", () => {
  assert.equal(languages.languageCode("yo"), "yo");
  assert.equal(languages.languageCode(" Yoruba "), "yo");
  assert.equal(languages.languageCode("german"), "de");
  assert.equal(languages.languageCode("Deutsch"), "de");
  for (const [name, code] of [
    ["Mandarin", "zh"],
    ["Cantonese", "zh"],
    ["Bengali", "bn"],
    ["Farsi", "fa"],
    ["Tagalog", "tl"],
    ["Flämisch", "nl"],
    ["Weißrussisch", "be"],
    ["Englischkenntnisse", "en"],
    ["Deutsch-Kenntnisse", "de"],
    // The dots stored apart from their letters, or left out.
    ["Türkisch".normalize("NFD"), "tr"],
    ["Turkisch", "tr"],
    ["Maori", "mi"],
    // An old code has the same name.
    ["Romanian", "ro"],
    ["Rumänisch", "ro"],
    ["Hebrew", "he"],
    ["Yiddish", "yi"],
  ])
    assert.equal(languages.languageCode(name), code, name);
  for (const word of ["Sprachkenntnisse", "Kenntnisse", "Native"])
    assert.equal(languages.languageCode(word), null, word);
  assert.equal(languages.languageCode("zz"), null);
  assert.equal(languages.languageCode("Klingon"), null);
  assert.equal(languages.languageName("de"), "German");
  assert.equal(languages.languageName("yo"), "Yoruba");
  assert.equal(languages.languageName("haw"), "Hawaiian");
  assert.equal(languages.languageName("zz"), "ZZ");
  assert.equal(languages.languageLabel("español"), "Español");
  assert.equal(languages.languageLabel("türkçe"), "Türkçe");
  assert.equal(
    languages.languageLabel("português do Brasil"),
    "Português do Brasil",
  );
  assert.equal(languages.languageLabel("italiano"), "Italiano");
});
