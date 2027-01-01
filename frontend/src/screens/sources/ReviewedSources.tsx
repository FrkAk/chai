import { useEffect, useRef, useState, type ReactNode } from "react";
import { usePreferences } from "../../query/preferences";
import { useLastMatching } from "../../query/shell";
import { BEGINS, sectionOf } from "../setup/model";
import { part } from "../../shell/part";
import { Main } from "../../shell/Main";
import { OldData } from "../../shell/OldData";
import { href, navigate, useRoute } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Check, Field, Input } from "../../ui/Field";
import { useOffline } from "../../ui/Frame";
import { capital, formatDay, named, plural } from "../../ui/format";
import { Over } from "../../ui/Over";
import { useSlip } from "../../ui/Slip";
import { Table } from "../../ui/Table";
import { Trouble } from "../../ui/Trouble";
import {
  MOST_CITIES,
  area,
  covered,
  offices,
  namedCities,
  places,
  fieldFirst,
  begins,
  checksLine,
  cityChoices,
  countryName,
  effectLine,
  listed,
  reach,
  reviewLines,
  scopeLine,
  type Choice,
  type Review,
} from "./directory";
import { Recovery } from "../settings/Recovery";
import { Terms, TermsNotice } from "./Terms";
import type { SourceView } from "./model";
import { inRecovery, waitingReason, type Gate } from "./waiting";
import { scheduleWords, standing } from "./words";
import {
  useCollectionSwitch,
  useGate,
  useKindLabels,
  useSources,
} from "./queries";
import type { useDirectory } from "./reviewed";
import { useDirectoryForm, type Form } from "./useDirectoryForm";
import "./sources.css";

const ReviewedCities = part(() => import("./ReviewedCities"), null);

/** How many sources the list shows, and how many more each time. */
const PAGE = 20;
const COLUMNS = [
  { label: "Source", width: "50%" },
  { label: "Offered by", width: "15%" },
  { label: "Where", width: "20%" },
  { label: "", width: "15%" },
];

type Entry = NonNullable<
  ReturnType<typeof useDirectory>["data"]
>["items"][number];

/** These boards keep only ads that name one of the reviewed cities. */
const needsCity = (entry: Entry) =>
  entry.kind === "avature" ||
  entry.kind === "phenom" ||
  entry.kind === "successfactors" ||
  entry.kind === "dvinci" ||
  entry.kind === "workday";

/** The list with an item put in or taken out. */
const toggled = (items: string[], item: string, on: boolean) =>
  on ? [...items, item] : items.filter((other) => other !== item);

/** What chai read about the rules of a site. */
function TermsOf({ entry, onClose }: { entry: Entry; onClose: () => void }) {
  return (
    <Over title="Their terms" size="slim" onClose={onClose}>
      <h2 className="ch-sign">{entry.terms.name}</h2>
      <p>{entry.terms.note}</p>
      <p>We last read them on {formatDay(entry.reviewed_on)}.</p>
      {entry.terms.url && (
        <div>
          <Terms site={entry.terms} />
        </div>
      )}
    </Over>
  );
}

/** Group the reviewed words by work country, exactly as they will be sent. */
function MapWords({ plan }: { plan: NonNullable<Review["map_search"]> }) {
  const { searches, days } = plan;
  const countries = new Set(
    searches.map(({ candidate_country }) => candidate_country),
  );
  return (
    <>
      {[...countries].map((code) => (
        <span key={code} className="map-words">
          {searches
            .filter((item) => item.candidate_country === code)
            .map(({ query }) => (
              <strong key={query} dir="auto">
                {query}
              </strong>
            ))}
          {countryName(code)}, last {days} days.{" "}
          {countries.size === 1 && "No CV is sent."}
        </span>
      ))}
      {countries.size > 1 && "No CV is sent."}
    </>
  );
}

/** One source of the list: take it or leave it, and what it reads. */
function Row({
  entry,
  labels,
  draft,
  home,
  checked,
  effect,
  plan,
  showWords,
  centres,
  setup,
  onChange,
  onTerms,
}: {
  entry: Entry;
  labels: Record<string, string>;
  draft: Choice;
  home: string;
  checked: boolean;
  /** What confirming does to it, when that is not simply its start. */
  effect: string;
  plan?: Review["map_search"];
  showWords: boolean;
  centres?: string[];
  setup: boolean;
  onChange: (on: boolean) => void;
  onTerms: () => void;
}) {
  const locations = covered(entry, draft);
  const country = countryName(locations[0][0]);
  const chosen = places(draft);
  const cities = chosen[locations[0][0]];
  const all = `all of ${country}`;
  const there = cities?.length ? `in ${named(cities)} or ` : "";
  const map = entry.kind === "career_ops";
  // Hiding one review must not hide a later set of words.
  const [toggle, setToggle] = useState<{ plan: typeof plan; open: boolean }>();
  const details = toggle && toggle.plan === plan ? toggle.open : showWords;
  const where = centres
    ? locations.length === Object.keys(chosen).length
      ? centres
      : locations.map(([code]) => countryName(code))
    : locations.flatMap(([code]) => chosen[code] ?? [countryName(code)]);
  return (
    <tr>
      <th scope="row">
        <Check
          checked={checked}
          onChange={(event) => onChange(event.target.checked)}
        >
          {entry.name}
        </Check>
        <span className="thin">
          {map ? (
            <>
              {checked && plan && !plan.searches.length ? (
                where.length ? (
                  <>
                    Add a job title in{" "}
                    <a href={href("names", {}, setup ? { from: "setup" } : {})}>
                      Names of your work
                    </a>
                    , then confirm here.
                  </>
                ) : (
                  "Choose a city or a whole country, then confirm here."
                )
              ) : (
                <>
                  Once a day.{" "}
                  {plan
                    ? `Sends your search words and ${draft.circles?.length || namedCities(draft).length ? "city" : "work country"} to ${new URL(plan.destination).hostname}.`
                    : entry.limitations}
                </>
              )}
              {details && !!plan?.searches.length && (
                <>
                  <MapWords plan={plan} />
                  Change your words in{" "}
                  <a href={href("preferences")}>What I look for</a>.{" "}
                  <TextButton
                    aria-label={`Their terms: ${entry.name}`}
                    onClick={onTerms}
                  >
                    Their terms
                  </TextButton>
                </>
              )}
            </>
          ) : (
            [
              `${capital(scheduleWords(entry))}.`,
              entry.limitations,
              entry.industries.length > 0 && `${entry.industries.join(", ")}.`,
            ]
              .filter(Boolean)
              .join(" ")
          )}
          {!map &&
            (draft.circles?.length ? (
              needsCity(entry) && (
                <>
                  <br />
                  {entry.kind === "avature"
                    ? "Only jobs within your chosen distance."
                    : "Only jobs that name a listed city, or a town around a large one. Those clearly outside your distance are left out."}
                </>
              )
            ) : needsCity(entry) ? (
              <>
                <br />
                {entry.kind === "avature"
                  ? `Only jobs in ${named(locations.flatMap(([code, names]) => names.filter((name) => chosen[code]?.includes(name) ?? true)))}.`
                  : "Only jobs that name a city you chose from this list, or a town around a large one."}
              </>
            ) : (
              (entry.abroad || (cities && entry.cities.length > 1)) && (
                <>
                  <br />
                  {locations.length > 1
                    ? "Chai checks this board once for the places you chose."
                    : home === country
                      ? `Only jobs ${cities ? `${there}for ${all}` : `in ${country}`}.`
                      : `Only jobs in ${named(cities ?? locations[0][1])} or open nationwide.`}
                </>
              )
            ))}
          {entry.terms.status !== "ok" && (
            <>
              <br />
              {entry.terms.note}
            </>
          )}
          {effect && (
            <>
              <br />
              <strong>{effect}</strong>
            </>
          )}
        </span>
      </th>
      <td>{labels[entry.kind] ?? capital(entry.kind)}</td>
      <td>
        {map
          ? listed(where)
          : locations.flatMap(([, names]) => names).join(", ") || capital(all)}
      </td>
      <td className="act">
        {map && plan?.searches.length ? (
          <TextButton
            aria-expanded={details}
            onClick={() => setToggle({ plan, open: !details })}
          >
            {details ? "Hide details" : "Details"}
          </TextButton>
        ) : (
          <TextButton
            aria-label={`Their terms: ${entry.name}`}
            onClick={onTerms}
          >
            Their terms
          </TextButton>
        )}
      </td>
    </tr>
  );
}

/** How many cities stand there before the others are asked for. */
const FIRST = 8;

/** The cities to take jobs from. The sources for the whole country always stay. */
function Cities({
  form: { draft, read, locked, change },
  country,
}: {
  form: Form & { draft: Choice };
  country: string;
}) {
  const directory = read!.directory;
  const { items } = directory;
  const home = items[0]?.country ?? draft.country;
  const national = items.filter((item) => home in offices(item));
  const chosen = places(draft);
  const countries = [
    ...new Set(items.flatMap((item) => Object.keys(offices(item)))),
  ];
  const multiple = countries.length > 1;
  const everywhereChosen =
    multiple && countries.every((code) => chosen[code] === null);
  const whole = chosen[home] === null && !everywhereChosen;
  /** Clear any countries that disappeared from the draft. */
  const choose = (names: string[] | null, includeHome = false) =>
    change({
      other_countries: undefined,
      ...area(directory, names, includeHome),
      ...(names?.length === 0 && !includeHome
        ? { country: draft.country }
        : {}),
    });
  const { yours, selection } = read!.state;
  const ticked = namedCities(draft);
  // A later release may add a country outside an earlier all-cities choice.
  if (!everywhereChosen) {
    for (const code of countries)
      if (code !== home && chosen[code] === null)
        ticked.push(
          ...new Set(items.flatMap((item) => offices(item)[code] ?? [])),
        );
  }
  // What was ticked when this opened stays above the others. No tick changes the order.
  const [begun] = useState(ticked);
  const first = [
    ...new Set([
      ...(yours ?? []),
      ...(selection ? namedCities(selection) : []),
      ...begun,
    ]),
  ];
  const choices = cityChoices(items, first);
  const [all, setAll] = useState(false);
  const short = Math.max(FIRST, first.length);
  // Keep the focused box mounted even after the owner unticks it.
  const [shown, setShown] = useState({
    country: !!draft.cities || choices.length > 0,
    everywhere: everywhereChosen || (!selection && !yours),
  });
  // Undo can restore a saved all-cities choice over a narrower draft.
  if (everywhereChosen && !shown.everywhere)
    setShown({ ...shown, everywhere: true });
  const { there } = reach(items, ticked);
  const { everywhere } = reach(
    national.filter(({ kind }) => draft.kinds.includes(kind)),
    [],
  );
  if (!shown.country) return null;
  const proposed =
    !selection &&
    !read?.state.suggested &&
    yours?.every((city) => ticked.includes(city));
  return (
    <div className="stack s" role="group" aria-label="Cities">
      <strong>Cities</strong>
      {proposed && (
        <p>Chai ticked {named(yours!)}, because you look for work there.</p>
      )}
      {!selection &&
        !read?.state.suggested &&
        !yours &&
        (everywhereChosen || (!multiple && whole)) && (
          <p>
            Chai found no city it knows in{" "}
            <a href={href("preferences")}>What I look for</a>.
            {multiple
              ? " It ticked all cities in all countries on this list."
              : ` It cannot say which of these sources are near you, so it ticked all of ${country}.`}
          </p>
        )}
      <div className="cities">
        <Check
          checked={whole}
          disabled={locked}
          onChange={({ target }) => choose(ticked, target.checked)}
        >
          All of {country} <span className="ch-soft">{national.length}</span>
        </Check>
        {multiple && (shown.everywhere || all || choices.length <= short) && (
          <Check
            checked={everywhereChosen}
            disabled={locked}
            onChange={({ target }) => choose(target.checked ? null : [])}
          >
            All cities <span className="ch-soft">{items.length}</span>
          </Check>
        )}
        {(all ? choices : choices.slice(0, short)).map(
          ({ name, sources }, index) => {
            const on = ticked.includes(name);
            return (
              <Check
                key={name}
                autoFocus={all && index === short}
                checked={on}
                disabled={locked || (!on && ticked.length >= MOST_CITIES)}
                onChange={() =>
                  choose(
                    toggled(ticked, name, !on),
                    whole && area(directory, [name]).country !== home,
                  )
                }
              >
                {name} <span className="ch-soft">{sources}</span>
              </Check>
            );
          },
        )}
      </div>
      {!all && choices.length > short && (
        <div>
          <TextButton onClick={() => setAll(true)}>
            Show {plural(choices.length - short, "more city", "more cities")}
          </TextButton>
        </div>
      )}
      {home in chosen && (
        <p>Munich and 11 more large cities come with the towns around them.</p>
      )}
      {ticked.length >= MOST_CITIES && (
        <p>One choice can have {MOST_CITIES} cities.</p>
      )}
      {chosen[home] && (
        <p>
          {ticked.length > 0 &&
            !there &&
            `No source on this list is in ${named(ticked)}. `}
          {plural(everywhere, "source")} for all of {country}{" "}
          {everywhere === 1 ? "stays" : "stay"} in the list.
        </p>
      )}
    </div>
  );
}

/** The cities, who offers it, and a name to find. */
function Choices({
  form,
  labels,
  country,
  find,
  onFind,
}: {
  form: Form;
  labels: Record<string, string>;
  country: string;
  find: string;
  onFind: (name: string) => void;
}) {
  const { draft, offer } = form;
  const oneCity =
    !draft?.circles?.length &&
    draft?.cities?.length === 1 &&
    !Object.keys(draft.other_countries ?? {}).length &&
    offer?.sources.length
      ? draft.cities[0]
      : null;
  const [expanded, setExpanded] = useState(!oneCity);
  if (!draft || !offer) return null;
  const kinds = offer.kinds
    .map((kind) => [kind, labels[kind] ?? capital(kind)])
    .sort(([, a], [, b]) => a.localeCompare(b));
  return (
    <aside
      className={oneCity && !expanded ? "stack folded" : "stack"}
      aria-label="Which sources"
    >
      {oneCity && (
        <div className="ch-row only-phone">
          <strong>
            {oneCity}, {countryName(draft.country)}
          </strong>
          <TextButton
            aria-expanded={expanded}
            onClick={() => setExpanded(!expanded)}
          >
            {expanded ? "Show list" : "Change"}
          </TextButton>
        </div>
      )}
      <div className="stack s">
        {!draft.circles?.length && (
          <Cities form={{ ...form, draft }} country={country} />
        )}
        <ReviewedCities form={{ ...form, draft }} />
      </div>
      <div className="stack s" role="group" aria-label="Offered by">
        <strong>Offered by</strong>
        {kinds.map(([kind, label]) => (
          <Check
            key={kind}
            checked={draft.kinds.includes(kind)}
            disabled={form.locked}
            onChange={(event) =>
              form.change({
                kinds: toggled(draft.kinds, kind, event.target.checked),
              })
            }
          >
            {label}
          </Check>
        ))}
      </div>
      <Field label="Find one">
        <Input
          type="search"
          placeholder="Name or industry"
          value={find}
          onChange={(event) => onFind(event.target.value)}
        />
      </Field>
    </aside>
  );
}

/** Why checks of the chosen sources wait, with the one thing to do about it. */
function Waits({ reasons }: { reasons: string[] }) {
  const { say } = useSlip();
  const { on, toggle } = useCollectionSwitch((text, refused) =>
    say({ text, stays: refused ? "refused" : undefined }),
  );
  return (
    <p>
      The checks wait: {reasons.join(", and ")}.{" "}
      {on === false && (
        <TextButton onClick={toggle}>Let all checks go on</TextButton>
      )}
    </p>
  );
}

/** What the box at the end says and offers. */
function useVerdict({
  form,
  recovery,
  running,
  scope,
}: {
  form: Form;
  recovery: boolean;
  /**
   * The sources of this list that run, undefined where one is not loaded; none
   * until the list of sources is read.
   */
  running: (SourceView | undefined)[];
  scope: (choice: Parameters<typeof scopeLine>[0]) => string;
}): { lead: string; more?: ReactNode; action: "confirm" | "again" | "none" } {
  const { outcome, refusal, now, changes, review, error } = form;
  const offline = useOffline();
  const again = "again" as const;
  const none = "none" as const;
  if (outcome === "sending")
    return { lead: "Confirming your choice.", action: none };
  if (recovery)
    return {
      lead: "First look at your data",
      more: "Chai asks you about it at the top of this page. Until you go on, it opens no job site.",
      action: none,
    };
  if (outcome === "changed")
    return {
      lead: refusal
        ? "Not confirmed: this list changed since you read it"
        : "This list changed since you read it",
      more: `${changes.slice(0, 5).join(" ")}${
        changes.length > 5 ? ` And ${changes.length - 5} more.` : ""
      } Your ticks are still here.`,
      action: again,
    };
  if (outcome === "refused")
    return {
      lead: "Not confirmed",
      more:
        refusal!.code === "recovery_required"
          ? "Your data was put back while you read this list."
          : refusal!.message,
      action: again,
    };
  if (outcome === "lost")
    return {
      lead: "Chai did not answer",
      more: `${
        now
          ? `Confirmed now: ${now.confirmed ? scope(now.confirmed) : "nothing"}.`
          : "It may have worked."
      } Your choice is not sent again by itself.`,
      action: again,
    };
  if (form.reviewing || (!review && !error && outcome !== "confirmed"))
    return { lead: "Looking at what starts.", action: none };
  if (error)
    return {
      lead: "Chai could not look at what starts",
      more: error.message,
      action: again,
    };
  if (outcome === "confirmed")
    return {
      lead: "This choice is confirmed",
      more: running.length > 0 && `${checksLine(running)}.`,
      action: none,
    };
  if (offline)
    return {
      lead: "You are offline",
      more: "Confirm when you are back online. Your ticks are still here.",
      action: none,
    };
  return { lead: "", action: "confirm" };
}

/** What starts, changes and stops, and the one confirmation for all of it. */
function Confirm({
  form,
  gate,
  running,
  waiting,
  own,
  country,
  labels,
}: {
  form: Form;
  gate: Gate;
  running: (SourceView | undefined)[];
  waiting: string[];
  /** The names of the person's own sources, by id. */
  own: Map<string, string>;
  country: string;
  labels: Record<string, string>;
}) {
  const { review, offer, outcome, read } = form;
  const scope = (choice: Parameters<typeof scopeLine>[0]) =>
    scopeLine(choice, labels, read?.directory.items ?? []);
  const recovery = inRecovery(gate);
  const { lead, more, action } = useVerdict({
    form,
    recovery,
    running,
    scope,
  });
  // What a person must read next takes the focus that the button loses.
  const news = useRef<HTMLDivElement>(null);
  const sent = useRef(false);
  useEffect(() => {
    if (sent.current && outcome !== "sending") news.current?.focus();
    sent.current = outcome === "sending";
  }, [outcome]);

  const held = !!useLastMatching()?.before_start;
  const lines =
    action === "confirm" ? reviewLines(review!, form.name, own, held) : [];
  const starts = !!review?.items.some(begins);
  const confirmed = read?.state.confirmed;
  const notices = new Map<string, Entry["terms"]>();
  const citySearches: string[] = [];
  if (action === "confirm") {
    const starting = new Set(
      review!.items
        .filter(({ effect }) => effect === "start")
        .map(({ key }) => key),
    );
    for (const { key, terms } of offer?.sources ?? []) {
      if (terms.site && starting.has(key) && terms.status !== "ok") {
        notices.set(terms.site, terms);
      }
    }
    for (const { key, city_searches: cities } of review!.items) {
      if (cities?.length) {
        citySearches.push(
          `${cities.length === 1 ? "the city name" : "the city names"} ${named(cities, cities.length)} to ${form.name(key)}`,
        );
      }
    }
  }
  return (
    <>
      {!!review?.lost?.length && (
        <div className="stack s">
          <strong>
            {plural(review.lost.length, "job")} would no longer match the
            changed sources
          </strong>
          <p>Jobs already saved stay in Jobs.</p>
          <div className="ch-rows">
            {review.lost.map((job, index) => (
              <div key={index}>
                <strong>{job.title}</strong>
                <br />
                {job.location || "No place given"}
              </div>
            ))}
          </div>
        </div>
      )}
      <div
        ref={news}
        tabIndex={-1}
        className="ch-note ch-row wrap"
        role="group"
        aria-label="What happens when you confirm"
      >
        <div className="grow">
          <strong className="lede" role="status">
            {lead || lines[0]}
          </strong>
          {more && (
            <>
              <br />
              {more}
            </>
          )}
          {action === "confirm" && (
            <>
              {starts && !waiting.length && (held || !review?.map_search) && (
                <>
                  <br />
                  {held
                    ? "Choose Start in First steps when you are ready."
                    : "The first jobs arrive in a few minutes."}
                </>
              )}
              {lines.slice(1).map((line) => (
                <p key={line}>{line}</p>
              ))}
              {citySearches.length > 0 && (
                <p>Chai sends {named(citySearches, citySearches.length)}.</p>
              )}
              {confirmed && !confirmed.map_added && (
                <p>
                  Until then your earlier choice counts: {scope(confirmed)}.
                </p>
              )}
            </>
          )}
          {form.refreshError && action !== "again" && (
            <p>
              Chai could not read this list again. This is how it was before.
            </p>
          )}
          {waiting.length > 0 && !form.locked && !recovery && (
            <Waits reasons={waiting} />
          )}
        </div>
        {action === "confirm" && (
          <Button main onClick={form.send}>
            {starts && !held ? "Confirm and start" : "Confirm"}
          </Button>
        )}
        {action === "again" && (
          <Button
            main
            busy={form.reviewing && "Looking"}
            onClick={() => {
              form.again();
              news.current?.focus();
            }}
          >
            Look again
          </Button>
        )}
      </div>
      {[...notices.values()].map((site) => (
        <TermsNotice key={site.site} site={site} />
      ))}
      <p className="ch-soft later">
        If this list changes while you read it, chai asks you to look again
        before anything starts.
      </p>
      {!!offer?.selection.kinds.length && (
        <p className="later">
          When we add sources that fit your choice, chai tells you. None starts
          by itself.
        </p>
      )}
      {!form.draft?.circles?.length &&
        offer?.sources.some(
          ({ cities, abroad }) => !cities.length && !abroad,
        ) && (
          <p className="later">
            Sources for all of {country} can also bring remote jobs from other
            countries.
          </p>
        )}
      {!form.draft?.circles?.length &&
        offer?.sources.some(
          (entry) =>
            entry.abroad && entry.kind !== "career_ops" && !needsCity(entry),
        ) && (
          <p className="later">
            On Ashby, Lever, Personio and Greenhouse boards with jobs abroad,
            chai skips jobs that only say “Remote” or “Anywhere”. It keeps jobs
            without a place and those open to all of Europe or the world.
          </p>
        )}
    </>
  );
}

/** The list with its choices, and the confirmation at its end. */
function List({
  form,
  sources,
  gate,
  country,
  setup,
}: {
  form: Form & {
    draft: Choice;
    offer: NonNullable<Form["offer"]>;
  };
  sources: ReturnType<typeof useSources>;
  gate: Gate;
  country: string;
  setup: boolean;
}) {
  const { draft, offer, review } = form;
  const labels = useKindLabels();
  const picked = namedCities(draft);
  const empty = !offer.kinds.length;
  const [find, setFind] = useState("");
  const [shown, setShown] = useState(PAGE);
  const [terms, setTerms] = useState<Entry>();

  const loaded = new Map(
    (sources.data?.items ?? []).map((source) => [source.id, source]),
  );
  const items = new Map(review?.items.map((item) => [item.key, item]));
  const wishes = usePreferences().data;
  const lines = wishes && sectionOf(wishes, "looking_for")?.items;
  const roles =
    lines
      ?.map(({ text }) => String(text ?? ""))
      .filter((line) => line.startsWith(BEGINS.work))
      .map((line) => line.slice(BEGINS.work.length))
      .join(" ") ?? "";
  const rows = fieldFirst(
    offer.sources,
    roles,
    picked.length ? picked : form.read?.state.yours,
  ).map((entry) => {
    const item = items.get(entry.key);
    const watch = item?.watch?.enabled ? item.watch : null;
    return { entry, item, on: !!watch, source: watch && loaded.get(watch.id) };
  });
  const waiting = new Set(
    rows
      .filter(
        ({ item, source }) =>
          (item && begins(item)) || source?.last_run?.state === "queued",
      )
      .map(({ entry }) => waitingReason(entry.kind, gate))
      .filter(Boolean),
  );
  const wanted = find.trim().toLowerCase();
  const found = rows.filter(
    ({ entry, item }) =>
      // Keep an outgoing search in sight even while the owner finds another employer.
      (entry.kind === "career_ops" && item && begins(item)) ||
      [entry.name, ...entry.industries].some((words) =>
        words.toLowerCase().includes(wanted),
      ),
  );
  /** What confirming does to a source, where the box does not say it all. */
  function effect({ entry, item, on, source }: (typeof rows)[number]) {
    const off = item?.status === "excluded" && item.effect === "none";
    if (
      !item ||
      item.effect === "start" ||
      (off && !item.manual_sources.length)
    )
      return "";
    if (entry.kind === "career_ops" && item.effect === "change")
      return "Chai keeps the previous searches until you confirm.";
    if (item.status === "proposed" && !on) return "";
    return effectLine(
      item,
      source
        ? standing(source, gate).line
        : on && !sources.isPending
          ? "It is on. How its check stands is not loaded"
          : "",
    );
  }
  const tick = (key: string) => ({
    checked: !draft.excluded_keys.includes(key),
    onChange: (on: boolean) =>
      form.change({ excluded_keys: toggled(draft.excluded_keys, key, !on) }),
  });

  return (
    <div className="cols reviewed">
      <Choices
        form={form}
        labels={labels}
        country={country}
        find={find}
        onFind={(name) => {
          setFind(name);
          setShown(PAGE);
        }}
      />
      <div>
        {form.locked && form.outcome !== "sending" && (
          <p>
            <strong>Your ticks wait until you look at this list again.</strong>{" "}
            <TextButton disabled={form.reviewing} onClick={form.again}>
              Look again
            </TextButton>
          </p>
        )}
        {form.edited && !form.locked && (
          <p className="unconfirmed">
            You changed this list and did not confirm it yet.{" "}
            <TextButton onClick={form.undo}>Undo my changes</TextButton>
          </p>
        )}
        {rows.some(({ entry }, i) => entry !== offer.sources[i]) && (
          <p className="later">
            Employers in fields you named in What I look for come first.
          </p>
        )}
        <fieldset disabled={form.locked} className="bare">
          <Table label="Reviewed sources" columns={COLUMNS}>
            {found.slice(0, shown).map((row) => (
              <Row
                key={row.entry.key}
                entry={row.entry}
                labels={labels}
                draft={draft}
                home={country}
                setup={setup}
                centres={
                  row.entry.kind === "career_ops" && draft.circles?.length
                    ? form.read?.nearby?.centres.map((city) => city.name)
                    : undefined
                }
                showWords={setup || !!(row.item && begins(row.item))}
                plan={review?.map_search}
                effect={effect(row)}
                onTerms={() => setTerms(row.entry)}
                {...tick(row.entry.key)}
              />
            ))}
            {!wanted &&
              offer.unlisted.map((key) => {
                const { checked, onChange } = tick(key);
                return (
                  <tr key={key}>
                    <th scope="row">
                      <Check
                        checked={checked}
                        onChange={(event) => onChange(event.target.checked)}
                      >
                        {key}
                      </Check>
                      <span className="thin">
                        No longer on this list. Off, it stays off if it comes
                        back.
                      </span>
                    </th>
                    <td />
                    <td />
                    <td />
                  </tr>
                );
              })}
          </Table>
        </fieldset>
        {!found.length && (
          <p className="tail">
            {empty && draft.circles?.length ? (
              "No reviewed sources cover these places yet. Choose another city or a whole country."
            ) : empty && picked.length ? (
              <>
                Chai has no reviewed employers in {named(picked)} yet. Choose
                another city or{" "}
                <a className="ch-link" href={href("source")}>
                  add your own source
                </a>
                .
              </>
            ) : empty ? (
              "Choose a city to see its employers."
            ) : wanted ? (
              "No source has this name."
            ) : (
              "Nothing fits. Tick at least one name under “Offered by”."
            )}
          </p>
        )}
        {found.length > shown && (
          <div className="ch-row tail">
            <span>
              1 to {shown} of {found.length}
            </span>
            <Button onClick={() => setShown(shown + PAGE)}>
              Show {Math.min(PAGE, found.length - shown)} more
            </Button>
          </div>
        )}
        {(!empty || form.read?.state.confirmed) && (
          <Confirm
            form={form}
            gate={gate}
            running={rows
              .filter(({ on }) => on && !sources.isPending)
              .map((row) => row.source || undefined)}
            waiting={[...waiting]}
            own={new Map([...loaded].map(([id, { name }]) => [id, name]))}
            country={country}
            labels={labels}
          />
        )}
      </div>
      {terms && <TermsOf entry={terms} onClose={() => setTerms(undefined)} />}
    </div>
  );
}

/** The sources that chai read and checked, taken with one confirmation. */
export default function Reviewed() {
  const { query } = useRoute();
  const { say } = useSlip();
  /** The first steps send a person here and want them back. */
  const setup = query.get("from") === "setup";
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);
  const held = !!useLastMatching()?.before_start;
  const form = useDirectoryForm((review: Review) => {
    const starting = review.items.filter(begins).length;
    say({
      text:
        starting && !held
          ? `${plural(starting, "source")} ${starting === 1 ? "starts" : "start"} now.${review.map_search ? "" : " The first jobs arrive in a few minutes."}`
          : "Your choice is confirmed.",
    });
    if (here.current)
      navigate(setup ? href("setup", {}, { step: "done" }) : href("sources"));
  });
  const { draft, offer } = form;
  const added =
    form.read?.state.confirmed?.map_added &&
    !form.edited &&
    form.review?.items.filter(begins).length === 1;
  const following = form.review?.items.filter(
    (item) => item.watch?.enabled,
  ).length;
  const sources = useSources();
  const gate = useGate(true);
  return (
    <>
      {offer && <OldData reads={[form.live, sources, ...gate.reads]} />}
      <Main>
        <div className="stack l">
          <div>
            <a
              className="ch-link"
              href={
                setup ? href("setup", {}, { step: "jobs" }) : href("sources")
              }
            >
              {setup ? "Back to the first steps" : "Back to the sources"}
            </a>
          </div>
          <h1 className="ch-sign-page">Reviewed sources</h1>
          <Recovery on="reviewed" />
          {draft && offer ? (
            <>
              <p className="lede">
                {added &&
                following &&
                form.review?.map_search?.searches.length ? (
                  `You already follow ${plural(following, "source")}. Confirm to start the new one.`
                ) : (
                  <>
                    {!setup &&
                      "We read the rules of each site before it came on this list. "}
                    Take off what you do not want, then confirm once.
                  </>
                )}
              </p>
              <List
                form={{ ...form, draft, offer }}
                sources={sources}
                gate={gate}
                setup={setup}
                country={countryName(
                  form.read!.directory.items[0]?.country ?? draft.country,
                )}
              />
            </>
          ) : form.read ? (
            <p className="lede">
              This version of chai has no reviewed sources. You can{" "}
              <a className="ch-link" href={href("source")}>
                add your own
              </a>
              .
            </p>
          ) : form.error ? (
            <Trouble
              title="Could not load the reviewed sources"
              onRetry={form.again}
              trying={form.reviewing}
            >
              Chai did not answer. Your own sources are not affected.
            </Trouble>
          ) : (
            <p className="lede" role="status">
              Loading the reviewed sources.
            </p>
          )}
        </div>
      </Main>
    </>
  );
}
