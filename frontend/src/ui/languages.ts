// Browser names for language tags from job checks and the person's own choices.
// Profile stores two-letter ISO 639-1 codes, including those added by name.

const [names, german] = ["en", "de"].map(
  (language) =>
    new Intl.DisplayNames([language], { type: "language", fallback: "none" }),
);

/** A primary language tag's name, or nothing for a code no language has. */
const displayName = (code: string) =>
  /^[a-z]{2,3}$/.test(code) ? names.of(code) : undefined;

/** A code's name: "de" is German, "yo" Yoruba; else the code itself. */
export const languageName = (code: string) =>
  displayName(code) ?? code.toUpperCase();

/** The languages offered by name, alphabetically: [code, name]. */
export const LANGUAGES: [string, string][] = (
  "ar bn bg ca zh hr cs da nl en et tl fi fr de el he hi hu id it ja ko lv lt " +
  "ms no fa pl pt ro ru sr sk sl es sw sv ta th tr uk ur vi"
)
  .split(" ")
  .map((code): [string, string] => [code, languageName(code)])
  .sort(([, one], [, other]) => one.localeCompare(other, "en"));

/**
 * Other names in English and German that the browser does not list, without
 * accents. chai keeps two letters, so Cantonese is kept as Chinese and Dari as
 * Persian.
 */
const OTHER_NAMES: Record<string, string> = {
  ar: "hocharabisch",
  az: "azeri",
  be: "weißrussisch belarusisch",
  bn: "bengali",
  de: "hochdeutsch schweizerdeutsch",
  es: "castilian kastilisch",
  fa: "farsi dari",
  gl: "galizisch",
  he: "ivrit iwrit",
  ht: "haitian haitianisch",
  km: "cambodian kambodschanisch",
  ku: "kurmanji kurmandschi sorani",
  ky: "kirghiz",
  mk: "makedonisch",
  my: "burmesisch",
  nl: "flemish flamisch hollandisch",
  pa: "panjabi",
  ps: "pushto paschtunisch",
  ro: "moldovan moldauisch",
  si: "sinhalese",
  sl: "slovene",
  tl: "tagalog",
  zh: "mandarin cantonese kantonesisch hochchinesisch",
};

/** A name without what makes no difference: capitals, accents, "-kenntnisse". */
const plain = (name: string) =>
  name
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .trim()
    .toLowerCase()
    .replace(/(?<=.)[- ]?kenntnisse$/, "");

/** The code of every name, filled when the first one is looked for. */
const codes = new Map<string, string>();

/**
 * What a person typed as another language, as a code to store: a two-letter
 * ISO 639-1 code ("yo") or a language's name in English or German ("Yoruba",
 * "Deutsch", "Englischkenntnisse"). Null when it is neither.
 */
export function languageCode(typed: string) {
  const value = plain(typed);
  if (value.length < 3) return displayName(value) ? value : null;
  if (!codes.size) {
    for (let first = 97; first <= 122; first += 1)
      for (let second = 97; second <= 122; second += 1) {
        const code = String.fromCharCode(first, second);
        for (const name of [names.of(code), german.of(code)])
          // Of two codes with one name the old one gives way: "ro", not "mo".
          if (
            name &&
            (!codes.has(plain(name)) || new Intl.Locale(code).language === code)
          )
            codes.set(plain(name), code);
      }
    for (const [code, others] of Object.entries(OTHER_NAMES))
      for (const name of others.split(" ")) codes.set(name, code);
  }
  return codes.get(value) ?? null;
}

const nativeNames = new Map<string, string>();

/** Capitalize a label in its own locale without changing the saved name or level. */
export function languageLabel(name: string) {
  const code = languageCode(name);
  if (!code && !nativeNames.size) {
    // Profile also has names like “español”. Keep this lookup out of language preferences.
    for (const locale of Intl.DisplayNames.supportedLocalesOf([
      ...new Set(codes.values()),
    ])) {
      const own = new Intl.DisplayNames(locale, { type: "language" }).of(
        locale,
      );
      if (own) nativeNames.set(plain(own), locale);
    }
  }
  const locale = code ?? nativeNames.get(plain(name)) ?? "und";
  return name.replace(/\p{L}/u, (letter) => letter.toLocaleUpperCase(locale));
}
