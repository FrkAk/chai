import type { Schema } from "../src/api/client";
import type { Page } from "./fixtures";

type Answer = Schema<"SourcePreviewResult">;

/** What a test finds at an invented company with 31 jobs in three places. */
export const FEW_PLACES = { München: 14, Berlin: 11, "Remote, Germany": 6 };
/** A long list of jobs in 43 places, the most frequent first. */
export const MANY_PLACES: Record<string, number> = Object.fromEntries(
  "München 350,Berlin 159,Hamburg 96,Remote Germany 61,Leipzig 44,Frankfurt am Main 38,Köln 31,Stuttgart 22,Gilching 12,Dresden 9,Bremen 8,Wien 8,Zürich 7,Nürnberg 6,Düsseldorf 6,Augsburg 5,Hannover 5,Ulm 4,Regensburg 4,Kiel 3,Rostock 3,Erfurt 3,Jena 3,Mainz 3,Karlsruhe 3,Mannheim 2,Heidelberg 2,Freiburg im Breisgau 2,Garching bei München 2,Aachen 2,Bonn 2,Münster 2,Bielefeld 2,Kassel 2,Göttingen 1,Potsdam 1,Magdeburg 1,Chemnitz 1,Lübeck 1,Salzburg 1,Graz 1,Basel 1,Bern 1"
    .split(",")
    .map((one) => {
      const [, name, jobs] = one.match(/^(.*) (\d+)$/)!;
      return [name, Number(jobs)];
    }),
);
const TITLES = [
  "Antenna engineer",
  "Backend engineer, ground segment",
  "Buyer, mechanical parts",
  "Data engineer, telemetry",
  "Electronics technician",
  "Integration engineer",
  "Payroll specialist",
  "Quality engineer",
  "Site electrician",
  "Working student, testing",
];
/** The one city of these tests that people write in two ways. */
const meant = (text: string) => (text === "Munich" ? "München" : text);

/**
 * Answer a test of a company as chai does: `places` says how many jobs are
 * where, `yours` where the person looks for work. Returns what was asked.
 */
export async function answerPlaces(
  page: Page,
  places: Record<string, number>,
  {
    yours = [] as string[],
    around = [] as string[],
    ...more
  }: Partial<Answer> & { yours?: string[]; around?: string[] } = {},
) {
  const asked: Schema<"SourceTest">[] = [];
  const all = Object.values(places).reduce((sum, jobs) => sum + jobs, 0);
  await page.route("**/api/v1/sources/preview", (route) => {
    const body: Schema<"SourceTest"> = route.request().postDataJSON();
    asked.push(body);
    const chosen = body.filters?.locations ?? [];
    const names = chosen.map(meant);
    const fitting = names.length ? names : Object.keys(places);
    const jobs = fitting.flatMap((name) =>
      Array.from({ length: places[name] ?? 0 }, () => name),
    );
    const listed = [...Object.keys(places), ...names].filter(
      (name, at, every) => every.indexOf(name) === at,
    );
    return route.fulfill({
      json: {
        kind: "greenhouse",
        url: body.url,
        config: { board: "halcyon" },
        total: Math.min(jobs.length, 10),
        preview_limit: 20,
        listed: jobs.length,
        on_list: all,
        read: all,
        whole_list: true,
        places: listed.map((name) => ({
          name,
          jobs: places[name] ?? 0,
          yours: yours.includes(name),
          around: around.includes(name),
          chosen: chosen.find((text) => meant(text) === name) ?? null,
        })),
        items: jobs.slice(0, 10).map((location, at) => ({
          source_key: `greenhouse:halcyon:${at}`,
          title: TITLES[at],
          location,
          posting: "Synthetic text",
        })),
        diagnostics: [],
        ...more,
      },
    });
  });
  return asked;
}
