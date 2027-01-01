import { CityPicker } from "./CityPicker";
import { cityDraft } from "./city";
import { TermsNotice } from "./Terms";
import { useRef, useState } from "react";
import { TextButton } from "../../ui/Button";
import { href } from "../../shell/router";
import { Check, Field, Input, Select } from "../../ui/Field";
import { COUNTRIES, SITES, countryIn, siteRisks } from "./model";
import {
  agesFor,
  detectBoard,
  nameOf,
  searchCity,
  type Draft,
  type problems,
} from "./form";
import { capital } from "../../ui/format";
import { useKindLabels, useSiteTerms } from "./queries";

/** What the page of a kind asks. */
export const QUESTIONS: Record<Draft["kind"], string> = {
  search: "What should chai search for?",
  company: "Which company?",
  feed: "Which feed?",
  arbeitnow: "The newest jobs of Arbeitnow",
  hn: "Who is hiring, on Hacker News",
};

type Problems = ReturnType<typeof problems>;
interface FormProps {
  draft: Draft;
  edit: boolean;
  submitted: boolean;
  errors: Problems;
  onChange: (part: Partial<Draft>) => void;
}

/** The words, the place and the sites of a search. */
function Search({ draft, errors, onChange, edit, submitted }: FormProps) {
  const cities =
    draft.places && !Array.isArray(draft.places) ? draft.places.cities : [];
  const city = cities[0];
  const agency = draft.sites.includes("arbeitsagentur");
  const terms = useSiteTerms();
  const blocked = terms.filter((site) => site.status === "blocked");
  return (
    <>
      <Field label="Words" error={errors.query}>
        <Input
          data-focus=""
          autoComplete="off"
          maxLength={300}
          value={draft.query}
          placeholder="backend engineer"
          onChange={(event) => onChange({ query: event.target.value })}
        />
      </Field>
      <p>
        Each job title needs a search of its own.{" "}
        <a className="ch-link" href={href("names")}>
          Add several at once
        </a>
      </p>
      {cities.map((entry, index) => (
        <CityPicker
          key={index}
          value={entry}
          submitted={submitted}
          unknown="Clear the city to search with your own words."
          onChange={(next) => {
            if (cities.length > 1 || draft.location !== entry.text) {
              const changed = [...cities];
              if (!next.text && entry.text) changed.splice(index, 1);
              else changed[index] = next;
              onChange({ places: { cities: changed } });
            } else if (!next.text && entry.text)
              onChange({ places: { cities: [] }, location: "" });
            else if (entry.picked === next.picked && entry.text === next.text)
              onChange({ places: { cities: [next] } });
            else onChange(searchCity(next));
          }}
        />
      ))}
      <div className="cols pair">
        {(!city || cities.length > 1 || draft.location !== city.text) && (
          <Field label="Place">
            <Input
              autoComplete="off"
              maxLength={300}
              value={draft.location}
              placeholder="Amsterdam"
              onChange={({ target: { value } }) =>
                onChange({
                  location: value,
                  country: draft.country || countryIn(value),
                })
              }
            />
          </Field>
        )}
        <Field
          label="Country"
          error={errors.country}
          hint="Needed for Indeed and Glassdoor."
        >
          <Select
            value={draft.country}
            onChange={(event) => onChange({ country: event.target.value })}
          >
            <option value="">No country</option>
            {COUNTRIES.map(([country, label]) => (
              <option key={country} value={country}>
                {label}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      {!city ? (
        <div>
          <TextButton
            onClick={() =>
              onChange({
                places: { cities: [{ ...cityDraft(), text: draft.location }] },
              })
            }
          >
            Choose by distance
          </TextButton>
        </div>
      ) : (
        <>
          {cities.length === 1 && !city.picked && (
            <div>
              <TextButton onClick={() => onChange({ places: { cities: [] } })}>
                Use the words alone
              </TextButton>
            </div>
          )}
          <p>
            {agency && !edit && "Arbeitsagentur gets the distance too. "}Chai
            checks the places after the site sends the ads. Jobs with unclear
            places stay in Jobs.
          </p>
        </>
      )}
      <div className="stack s" role="group" aria-label="Sites">
        <strong>Sites</strong>
        {SITES.filter(
          ([id]) =>
            !["eleman", "kariyer"].includes(id) ||
            (draft.country === "türkiye" &&
              terms.some((site) => site.site === id)) ||
            draft.sites.includes(id),
        ).map(([id, label]) => (
          <Check
            key={id}
            checked={draft.sites.includes(id)}
            aria-invalid={!!errors.sites || undefined}
            onChange={(event) =>
              onChange({
                sites: event.target.checked
                  ? [...draft.sites, id]
                  : draft.sites.filter((site) => site !== id),
              })
            }
          >
            {label}
          </Check>
        ))}
        {errors.sites && <strong role="alert">{errors.sites}</strong>}
      </div>
      {siteRisks(terms, draft.sites).map((site) => (
        <TermsNotice key={site.name} site={site} />
      ))}
      {agency && (edit || !city) && draft.location.trim() && (
        <Field label="Radius for Arbeitsagentur">
          <Select
            value={draft.radius ?? 25}
            onChange={(event) =>
              onChange({ radius: Number(event.target.value) })
            }
          >
            {[
              ...new Set([0, 10, 15, 25, 50, 100, 200, draft.radius ?? 25]),
            ].map((km) => (
              <option key={km} value={km}>
                {km ? km + " km" : "In town"}
              </option>
            ))}
          </Select>
        </Field>
      )}
      {blocked.length > 0 && (
        <p className="ch-soft thin">
          Chai never opens{" "}
          {blocked.map((site, index) => (
            <span key={site.name}>
              {index > 0 && (index === blocked.length - 1 ? " or " : ", ")}
              {site.url ? (
                <a href={site.url} target="_blank" rel="noreferrer">
                  {site.name}
                </a>
              ) : (
                site.name
              )}
            </span>
          ))}
          : their terms forbid it. You can copy the text of an ad there into Add
          a job.
        </p>
      )}
      <Field label="Not older than">
        <Select
          value={draft.hours}
          onChange={(event) => onChange({ hours: Number(event.target.value) })}
        >
          {agesFor(draft.hours).map(([hours, label]) => (
            <option key={hours} value={hours}>
              {label}
            </option>
          ))}
        </Select>
      </Field>
    </>
  );
}

/** The one address of a company or a feed. */
function Address({
  draft,
  errors,
  onChange,
  board,
}: FormProps & { board: string }) {
  const labels = useKindLabels();
  const feed = draft.kind === "feed";
  const found = feed ? null : detectBoard(draft.url);
  const notice = useSiteTerms().find((site) => site.site === found?.kind);
  const hint = errors.url
    ? "It should start with https://"
    : feed
      ? "A public RSS or Atom address with job ads."
      : board && !draft.url.trim()
        ? `Chai follows “${board}” without an address.`
        : found
          ? `Chai reads it through ${labels[found.kind] ?? capital(found.kind)}.`
          : "The page that lists their open jobs.";
  const field = (
    <Field
      label={feed ? "Its address" : "Their careers page"}
      error={errors.url}
      hint={hint}
    >
      <Input
        type="url"
        inputMode="url"
        data-focus=""
        autoComplete="off"
        maxLength={2000}
        value={draft.url}
        placeholder={
          feed
            ? "https://example.org/jobs.rss"
            : "https://careers.example.org/jobs"
        }
        onChange={(event) => onChange({ url: event.target.value })}
      />
    </Field>
  );
  return notice ? (
    <>
      {field}
      <TermsNotice site={notice} />
    </>
  ) : (
    field
  );
}

const ABOUT = {
  arbeitnow:
    "A job board with ads in Germany, remote or without a place. Free for your own search; the list links back to it.",
  hn: "Each month companies answer one thread there. Chai reads each answer as one job. Mostly software, often remote.",
};

/** What chai has to know about a source, and what narrows it down. */
export function Details({
  narrowed,
  board,
  titles,
  ...form
}: FormProps & {
  /** Go straight to the words a title must have. */
  narrowed: boolean;
  /** The board of a saved source that has no address. */
  board: string;
  /** The job titles the person looks for. */
  titles: string;
}) {
  const { draft, onChange } = form;
  const include = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(
    narrowed ||
      !!(draft.include || draft.exclude || draft.companies || draft.name),
  );
  const line = (
    key: "include" | "exclude" | "companies" | "name",
    label: string,
    placeholder: string,
    more = {},
  ) => (
    <Field label={label}>
      <Input
        autoComplete="off"
        value={draft[key]}
        placeholder={placeholder}
        onChange={(event) => onChange({ [key]: event.target.value })}
        {...more}
      />
    </Field>
  );
  return (
    <>
      {draft.kind === "search" ? (
        <Search {...form} />
      ) : draft.kind === "arbeitnow" || draft.kind === "hn" ? (
        <p>{ABOUT[draft.kind]}</p>
      ) : (
        <Address {...form} board={board} />
      )}
      <details
        className="tucked"
        open={open}
        onToggle={(event) => setOpen(event.currentTarget.open)}
      >
        <summary>Narrow it down</summary>
        <div className="stack">
          {line(
            "include",
            "The title must have one of these words",
            "engineer, developer",
            { ref: include, ...(narrowed && { "data-focus": "" }) },
          )}
          {titles && !draft.include && (
            <TextButton
              onClick={() => {
                onChange({ include: titles });
                include.current?.focus();
              }}
            >
              Use my job titles
            </TextButton>
          )}
          {line("exclude", "Skip titles with", "intern, working student")}
          {["search", "hn", "arbeitnow"].includes(draft.kind) &&
            line(
              "companies",
              "Skip companies",
              "Agencies that repeat other ads",
            )}
          {line(
            "name",
            "Name of this source",
            nameOf({ ...draft, name: "" }) || "We name it if you do not",
            { maxLength: 200 },
          )}
          <p className="ch-soft">Put a comma between several words.</p>
        </div>
      </details>
    </>
  );
}
