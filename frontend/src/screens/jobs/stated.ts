// What the site of a job states of it, else what a check read in its ad, in words.
// No React and no requests: tested directly (tests/jobs.test.mjs).
import { capital, named } from "../../ui/format.ts";
import { languageName } from "../../ui/languages.ts";
import {
  deadlineOf,
  deadlinePassed,
  payOf,
  salaryText,
  type Job,
} from "./model.ts";
import { dayText } from "./summary.ts";

const FROM_HOME = {
  no: "no home office",
  some_days: "some days from home",
  full: "fully from home",
  not_said: "",
};
const CONTRACTS = {
  permanent: "Permanent",
  fixed_term: "Fixed term",
  freelance: "Freelance",
  internship: "Internship",
  not_said: "",
};
/** What a check read, with whether chai found its words in the ad. Nothing stays nothing. */
const read = (value: string, quote = "") =>
  value && `${value} (says the ${quote ? "ad" : "check"})`;

/** What the site states about a job, else what a check read in its ad, for the list beside it. */
export function factsOf(job: Job, now = new Date()) {
  const ad = job.verdict?.ad;
  const facts: { label: string; value: string }[] = [
    {
      label: "Pay",
      value:
        salaryText(job.site_salary, true) ||
        read(payOf(job, true), ad?.pay.quote) ||
        "Not given",
    },
    { label: "Closes", value: closesText(job, now) },
  ];
  const mode = job.signals.evidence?.find(
    (item) => item.fact === "work_mode" && !item.disputed,
  )?.value;
  const style =
    mode === "onsite"
      ? "On site"
      : typeof mode === "string"
        ? capital(mode)
        : "";
  const place =
    style && !job.location.toLowerCase().startsWith(style.toLowerCase())
      ? [style, job.location].filter(Boolean).join(", ")
      : job.location;
  const home =
    !style && ad && read(FROM_HOME[ad.home_office.value], ad.home_office.quote);
  if (place || home)
    facts.push({
      label: "Work place",
      value: capital([place, home].filter(Boolean).join(", ")),
    });
  const countries = openTo(job, mode === "remote");
  if (countries) facts.push({ label: "Open to", value: countries });
  const kind = jobTypeText(job.job_type);
  const siteHours =
    kind === "Full time" ||
    kind === "Part time" ||
    kind === "Full or part time";
  const checkedHours = ad?.hours;
  const hours = siteHours
    ? kind
    : checkedHours &&
      checkedHours.value !== "not_said" &&
      read(jobTypeText(checkedHours.value), checkedHours.quote);
  const contract = job.site_contract
    ? CONTRACTS[job.site_contract]
    : (siteHours ? "" : kind) ||
      (ad && read(CONTRACTS[ad.contract.value], ad.contract.quote));
  const type = [hours, contract].filter(Boolean).join(", ");
  if (type) facts.push({ label: "Job type", value: type });
  // No site has a field for these.
  const groups = new Map<string, NonNullable<typeof ad>["languages"]>();
  ad?.languages.forEach((row, index) => {
    const key =
      row.choice == null ? String(index) : `${row.need}:${row.choice}`;
    const group = groups.get(key);
    if (group) group.push(row);
    else groups.set(key, [row]);
  });
  const spoken = named(
    [...groups.values()].map((group) => {
      const names = group.map(({ language, level }) =>
        level ? `${language} ${level}` : language,
      );
      return read(
        `${names.join(" or ")} ${group[0].need}`,
        group.find((row) => row.quote)?.quote,
      );
    }),
    Infinity,
  );
  const written = job.signals.languages.map(languageName).join(" and ");
  if (spoken || written)
    facts.push({
      label: "Languages",
      value: [spoken, written && `The ad is in ${written}`]
        .filter(Boolean)
        .join(". "),
    });
  return facts;
}
/** Show only countries the site lists separately from the location. */
function openTo({ metadata }: Job, flagged: boolean) {
  const given = metadata.eligible_countries as string[] | undefined;
  if (given?.length)
    return `${named(given, 4)} (a field of the site, can be a default)`;
  return flagged ? "Not given" : "";
}

/** When an ad closes: "29 December", or that this day is over. */
function closesText(job: Job, now: Date) {
  const deadline = deadlineOf(job.metadata);
  if (!deadline) return "Not given";
  const day = dayText(deadline, now);
  if (!deadlinePassed(deadline, now)) return day;
  // Some ads stay open after their date: only its source can tell.
  return job.signals.no_longer_listed
    ? `Closed on ${day}`
    : `The date passed on ${day}`;
}
const JOB_TYPES: Record<string, string> = {
  fulltime: "Full time",
  parttime: "Part time",
  internship: "Internship",
  contract: "Contract",
  temporary: "Temporary",
};
/** A job type as words: "fulltime" is "Full time". */
export function jobTypeText(value?: string | null) {
  if (!value) return "";
  return (
    JOB_TYPES[value.toLowerCase().replace(/[\s_-]/g, "")] ||
    capital(value.replaceAll("_", " "))
  );
}
