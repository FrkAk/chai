import { capital } from "../../ui/format.ts";

/** Arbeitnow's terms ask for a link back wherever its jobs are shown. */
export const ARBEITNOW_URL = "https://www.arbeitnow.com";

const PROVIDERS: Record<string, string> = {
  linkedin: "LinkedIn",
  zip_recruiter: "ZipRecruiter",
  google: "Google Jobs",
  dvinci: "d.vinci",
  rss: "Feed",
  hnhiring: "HN Who is hiring",
  manual: "Added one by one",
};

/** A source as words: "linkedin" is "LinkedIn". */
export const sourceName = (source: string) =>
  PROVIDERS[source] || capital(source.replaceAll("_", " "));
