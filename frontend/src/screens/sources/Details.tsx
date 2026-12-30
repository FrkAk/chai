import { useRef, useState } from "react";
import { TextButton } from "../../ui/Button";
import { href } from "../../shell/router";
import { Check, Field, Input, Select } from "../../ui/Field";
import { COUNTRIES, SITES, countryIn, siteRisks } from "./model";
import {
  agesFor,
  detectBoard,
  nameOf,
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
  errors: Problems;
  onChange: (part: Partial<Draft>) => void;
}

/** The words, the place and the sites of a search. */
function Search({ draft, errors, onChange }: FormProps) {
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
      <div className="cols pair">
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
      <div className="stack s" role="group" aria-label="Sites">
        <strong>Sites</strong>
        {SITES.map(([id, label]) => (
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
      {draft.sites.includes("arbeitsagentur") && draft.location.trim() && (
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

/** Show the terms beside the source they apply to. */
export function TermsNotice({
  site,
}: {
  site: ReturnType<typeof useSiteTerms>[number];
}) {
  return (
    <p>
      <strong>Good to know:</strong> {site.note}{" "}
      {site.url && <Terms site={site} />}
    </p>
  );
}

/** Where the terms of a site were read. */
export function Terms({
  site,
}: {
  site: { name: string; url?: string | null };
}) {
  return (
    <a
      className="ch-link"
      href={site.url!}
      target="_blank"
      rel="noreferrer"
      aria-label={`Their terms: ${site.name}`}
    >
      Their terms
    </a>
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
