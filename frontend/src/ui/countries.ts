// The countries a person can live in, kept as ISO 3166-1 codes, and the one that
// a text names. No React: tested directly (tests/countries.test.mjs).

const [names, german] = ["en", "de"].map(
  (language) =>
    new Intl.DisplayNames([language], { type: "region", fallback: "none" }),
);

/** Regions that the browser has a name for, but the server takes as no country. */
const NO_COUNTRY = "AC CP CQ DG EA EU EZ IC QO TA UN XA XB XK ZZ".split(" ");

/** The name of a country: "Germany" for "DE". */
export const countryName = (code: string) => names.of(code) ?? code;

/** Every country by its name: [code, name]. */
export const countries = () => {
  const letters = [..."ABCDEFGHIJKLMNOPQRSTUVWXYZ"];
  return letters
    .flatMap((first) => letters.map((second) => first + second))
    .filter(
      (code) =>
        names.of(code) &&
        !NO_COUNTRY.includes(code) &&
        // An old code, such as "DD", is one of another country now.
        new Intl.Locale(`und-${code}`).region === code,
    )
    .map((code): [string, string] => [code, countryName(code)])
    .sort(([, one], [, other]) => one.localeCompare(other, "en"));
};

/** Names that the browser does not list, without accents. */
const OTHER_NAMES: Record<string, string> = {
  uk: "GB",
  england: "GB",
  scotland: "GB",
  wales: "GB",
  "great britain": "GB",
  holland: "NL",
  usa: "US",
};
/** Large towns, without accents. */
const TOWNS: Record<string, string> = {
  AT: "wien|vienna|graz|linz|salzburg|innsbruck",
  CA: "toronto|vancouver|montreal",
  CH: "zurich|genf|geneva|basel|bern|lausanne",
  CZ: "prag|prague",
  DE:
    "berlin|hamburg|munchen|munich|koln|cologne|frankfurt|frankfurt am main|stuttgart|" +
    "dusseldorf|leipzig|dortmund|essen|bremen|dresden|hannover|hanover|nurnberg|nuremberg|" +
    "bonn|mannheim|karlsruhe|heidelberg|darmstadt|aachen|freiburg|potsdam",
  DK: "kopenhagen|copenhagen",
  ES: "madrid|barcelona",
  FR: "paris",
  GB: "london",
  IE: "dublin",
  IN: "bangalore|bengaluru",
  IT: "rom|rome|mailand|milan",
  JP: "tokyo",
  NL: "amsterdam",
  PL: "warschau|warsaw",
  PT: "lissabon|lisbon",
  SE: "stockholm",
  US: "new york|san francisco|seattle|boston|austin",
};

/** A name without what makes no difference: capitals and accents. */
const plain = (name: string) =>
  name.normalize("NFD").replace(/\p{M}/gu, "").trim().toLowerCase();

/** The code of every name, filled when the first one is looked for. */
const codes = new Map<string, string>();

/** The code of the country with this name in English or German, if there is one. */
export function countryCode(name: string) {
  if (!codes.size) {
    for (const [code, english] of countries())
      for (const one of [english, german.of(code)!])
        codes.set(plain(one), code);
    for (const [one, code] of Object.entries(OTHER_NAMES)) codes.set(one, code);
    // More often the state: "Atlanta, Georgia".
    codes.delete("georgia");
  }
  return codes.get(plain(name));
}
const countryOfTown = (town: string) =>
  Object.keys(TOWNS).find((code) =>
    TOWNS[code]!.split("|").includes(plain(town)),
  );

/** The country of the first text that names exactly one, itself or by a large town, or "". */
export function countryIn(texts: string[]) {
  for (const text of texts) {
    const found = new Set(
      text
        .split(/[,;:/|·•\n()]|\s[-–]\s|\b(?:or|and|in|oder|und|remote)\b/i)
        // "D-10115 Berlin"
        .map((part) => part.trim().replace(/^(?:[a-z]{1,2}-)?\d{4,5}\s+/i, ""))
        .flatMap((part, at, all) => {
          // "Munich, North Dakota" is another town.
          const next = all[at + 1] ?? "";
          const other =
            /^\p{Lu}/u.test(next) && !countryCode(next) && !countryOfTown(next);
          return (
            countryCode(part) ?? (other ? null : countryOfTown(part)) ?? []
          );
        }),
    );
    if (found.size === 1) return [...found][0]!;
  }
  return "";
}
