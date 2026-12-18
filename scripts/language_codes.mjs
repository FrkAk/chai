// Run with Node 26 to refresh the service's copy of the dashboard's Intl data.
import { writeFileSync } from "node:fs";

const names = new Intl.DisplayNames("en", { type: "language", fallback: "none" });
const codes = {};
const letters = Array.from({ length: 26 }, (_, i) => String.fromCharCode(97 + i));
for (const first of letters)
  for (const second of letters)
    for (const last of ["", ...letters]) {
      const code = first + second + last;
      if (names.of(code)) codes[code] = new Intl.Locale(code).language;
    }

writeFileSync(
  new URL("../backend/chai/language_codes.json", import.meta.url),
  JSON.stringify(codes, null, 2) + "\n",
);
