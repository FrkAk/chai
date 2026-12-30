// Profile as it is read: its parts, how its days read and what stands beside a
// fact. Pure (no React, no client), so it is tested directly
// (tests/profile-display.test.mjs).
import { named } from "../../ui/format.ts";
import type { Entry } from "./data.ts";
import { MONTHS } from "../../ui/days.ts";
import { checkOf, type Dates, type Fact, type Kind } from "./model.ts";

/** The parts of the profile that are made of entries, in their order. */
export const PARTS = [
  { id: "work", title: "Work", add: "Add work", kind: "experience" },
  {
    id: "education",
    title: "Education",
    add: "Add education",
    kind: "education",
  },
  { id: "projects", title: "Projects", add: "Add a project", kind: "project" },
  { id: "other", title: "Other", add: "Add something else", kind: "other" },
  { id: "skills", title: "Skills", add: "Add skills", kind: "skill" },
  {
    id: "languages",
    title: "Languages",
    add: "Add a language",
    kind: "language",
  },
] as const satisfies {
  id: string;
  title: string;
  add: string;
  /** The kind a new entry of this part starts with. */
  kind: Kind;
}[];
export type Part = (typeof PARTS)[number];

/** What an entry is, and what its name and its place in the world are called. */
export const KIND_WORDS: Record<
  Kind,
  { is: string; title: string; where: string }
> = {
  experience: { is: "Work", title: "Job title", where: "Employer" },
  education: { is: "Education", title: "Degree or subject", where: "School" },
  project: { is: "Project", title: "What it is called", where: "For whom" },
  award: { is: "Award", title: "What it is called", where: "From" },
  publication: { is: "Publication", title: "Title", where: "Published in" },
  skill: { is: "Skills", title: "What they are", where: "Where" },
  language: { is: "Language", title: "Language", where: "Learned at" },
  course: {
    is: "Course or certificate",
    title: "What it is called",
    where: "From",
  },
  fact: { is: "Fact", title: "The fact", where: "Where" },
  other: { is: "Other", title: "What it is called", where: "Where" },
};

/** The part an entry belongs to. */
export function partOf(kind: string): Part["id"] {
  if (kind === "experience") return "work";
  if (kind === "education" || kind === "course") return "education";
  if (kind === "project") return "projects";
  if (kind === "skill") return "skills";
  if (kind === "language") return "languages";
  return "other";
}

/** "2021-03" as "March 2021", and "2016" as it is. */
function monthOf(value: string) {
  const [year, month] = value.split("-");
  return month ? `${MONTHS[Number(month) - 1]} ${year}` : year;
}

/** "March 2021 to now", "2016 to 2018", "2024"; nothing without a start. */
export function periodOf(dates?: Partial<Dates> | null) {
  if (!dates?.start) return "";
  const start = monthOf(dates.start);
  if (dates.kind !== "period") return start;
  if (dates.current) return `${start} to now`;
  return dates.end ? `${start} to ${monthOf(dates.end)}` : start;
}

/** What stands beside a fact: hidden first, then what is left to do. */
export function stateOf(fact: Fact): {
  is?: "ok" | "ask" | "hid";
  words: string;
} {
  if (fact.visibility === "hidden") return { is: "hid", words: "Hidden" };
  const check = checkOf(fact);
  if (check === "unverified") return { words: "Not checked" };
  if (fact.visibility === "ask") return { is: "ask", words: "Ask first" };
  return { is: "ok", words: "Checked" };
}

/** Facts a person reads and answers in a minute. */
const PER_MINUTE = 3;

/** How long so many facts take: "About 5 minutes". */
export function timeFor(facts: number) {
  const minutes = Math.ceil(facts / PER_MINUTE);
  return minutes === 1 ? "About a minute" : `About ${minutes} minutes`;
}

/** The name, how to be reached, and a few words: one form. */
export interface Me {
  name: string;
  headline: string;
  location: string;
  email: string;
  phone: string;
  summary: string;
  links: { label: string; url: string }[];
}

/** What its fields are called. */
export const ME_WORDS: Record<keyof Me, string> = {
  name: "Name",
  headline: "What I am",
  location: "Place",
  email: "Email",
  phone: "Phone",
  summary: "Who I am, in a few words",
  links: "Links",
};

/** Which of these entries job checks cannot use yet, by name. */
export function onlyChecked(entries: Entry[]) {
  const names = entries.flatMap(({ needs_check, title }) =>
    needs_check ? title : [],
  );
  return (
    names.length > 0 &&
    `Job checks can use ${named(names)} only after you check ${names.length === 1 ? "it" : "them"} in Profile.`
  );
}
