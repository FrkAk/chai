// Days as people write them, free of React so they can be tested.

export const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

/** The ISO day of a local date. */
const iso = (year: number, month: number, day: number) =>
  `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;

/** Today on this computer, as an ISO day. */
export function today(now = new Date()) {
  return iso(now.getFullYear(), now.getMonth() + 1, now.getDate());
}

/** A day so many days from today. */
export function inDays(days: number) {
  const day = new Date();
  day.setDate(day.getDate() + days);
  return today(day);
}

/** An ISO day in words: "2027-01-03" is "3 January 2027". */
export function dayWords(day: string) {
  const [year, month, date] = day.split("-").map(Number);
  return date ? `${date} ${MONTHS[month - 1]} ${year}` : "";
}

/** The number of a month by its name or its first three letters or more. */
function monthNumber(word: string) {
  const start = word.toLowerCase().replace(/\.$/, "");
  if (start.length < 3) return 0;
  return MONTHS.findIndex((name) => name.toLowerCase().startsWith(start)) + 1;
}

/** The ISO day if the calendar has it: 31 February is none. */
function real(year: number, month: number, day: number) {
  const date = new Date(year, month - 1, day);
  return date.getMonth() === month - 1 && date.getDate() === day
    ? iso(year, month, day)
    : null;
}

/**
 * The ISO day of what was typed, "" for nothing, or null if it cannot be
 * read. It takes "3 January 2027", "Jan 3, 2027", "3.1.2027", "2027-01-03",
 * today, tomorrow and yesterday. Without a year it is the nearest such day.
 * "3/1/2027" means two different days to different people, so it is not read.
 */
export function readDay(text: string, now = new Date()): string | null {
  const words = text.trim().toLowerCase();
  if (!words) return "";
  const near = ["yesterday", "today", "tomorrow"].indexOf(words);
  if (near >= 0)
    return today(
      new Date(now.getFullYear(), now.getMonth(), now.getDate() + near - 1),
    );
  const dashed = words.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/);
  if (dashed) return real(+dashed[1], +dashed[2], +dashed[3]);
  const dotted = words.match(/^(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})?$/);
  const named =
    words.match(/^(\d{1,2})\.?\s+(\p{L}+\.?),?(?:\s+(\d{4}))?$/u) ??
    words
      .match(/^(\p{L}+\.?)\s+(\d{1,2}),?(?:\s+(\d{4}))?$/u)
      ?.map((part, index, all) =>
        index === 1 ? all[2] : index === 2 ? all[1] : part,
      );
  const found = dotted ?? named;
  if (!found) return null;
  const day = +found[1];
  const month = dotted ? +found[2] : monthNumber(found[2]);
  if (found[3]) return real(+found[3], month, day);
  const year = now.getFullYear();
  const distance = (date: string) =>
    Math.abs(new Date(`${date}T00:00`).getTime() - now.getTime());
  return (
    [year - 1, year, year + 1]
      .map((year) => real(year, month, day))
      .filter((date) => date !== null)
      .sort((one, other) => distance(one) - distance(other))[0] ?? null
  );
}
