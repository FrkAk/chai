import type { ReactNode } from "react";
import type { Schema } from "../../api/client";
import { useShell } from "../../shell/context";
import { part } from "../../shell/part";
import { href, navigate } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { named, plural } from "../../ui/format";
import { Waiting } from "../../ui/Trouble";
import { useEntries } from "../profile/data";
import { fromCv } from "./fromCv";
import { within } from "../sources/city";
import {
  countryName,
  covered,
  offices,
  proposal,
  reach,
} from "../sources/directory";
import { NamesOffer } from "../sources/NamesOffer";
import { useDirectory, useSelection } from "../sources/reviewed";
import { Looking } from "./Looking";

const NEXT = href("setup", {}, { step: "done" });

/** Reuse the search editor without loading it on the earlier steps. */
const FirstSearches = part<{ jobs: string[]; other: ReactNode }>(
  () =>
    import("../sources/JobTitles").then(({ FirstSearches }) => ({
      default: FirstSearches,
    })),
  <Waiting>Reading your job titles.</Waiting>,
);

/** What the reviewed list holds, once it is known. */
function useReviewed() {
  const directory = useDirectory().data;
  const items = directory?.items;
  const { data: chosen, isPending } = useSelection();
  /** "11 sources in Munich and 17 for all of Germany. " */
  function count() {
    if (!items?.length || isPending) return "";
    if (chosen?.suggested) {
      const area = chosen.suggested;
      const count = items.filter((item) => covered(item, area).length).length;
      return count
        ? plural(count, "source") + " for your choice. "
        : "No reviewed sources cover this city. ";
    }
    if (
      items.some((entry) =>
        Object.keys(offices(entry)).some((code) => code !== items[0].country),
      )
    ) {
      const places = proposal(directory!, chosen?.yours ?? null)!;
      const count = items.filter(
        (entry) => covered(entry, places).length,
      ).length;
      return chosen?.yours
        ? `${plural(count, "source")} for ${named(chosen.yours)}. `
        : `${plural(count, "source")} in several countries. `;
    }
    const country = countryName(items[0].country);
    if (!chosen?.yours)
      return `${plural(items.length, "source")} in ${country}. `;
    const { there, everywhere } = reach(items, chosen.yours);
    const yours = named(chosen.yours);
    return there
      ? `${plural(there, "source")} in ${yours} and ${everywhere} for all of ${country}. `
      : `${plural(everywhere, "source")} for all of ${country}, none in ${yours}. `;
  }
  return {
    /** This version of chai has no list. */
    none: items?.length === 0,
    words: chosen?.confirmed
      ? "Your choice is saved"
      : `${count()}${chosen?.suggested || chosen?.yours ? "On when you start" : "Choose where to look"}`,
  };
}

/** Keep the reviewed list and the editable job searches on the same step. */
export default function Places({
  city,
}: {
  city?: Schema<"SearchCity"> | null;
}) {
  const reviewed = useReviewed();
  const entries = useEntries();
  const { addFirstJob } = useShell();
  return (
    <>
      <h1 className="ch-sign" tabIndex={-1}>
        Where should chai look?
      </h1>
      {city && <p>{within(city)}.</p>}
      {!reviewed.none && (
        <div className="ch-row wrap">
          <div className="grow">
            <h2 className="ch-lead">Reviewed sources</h2>
            <p>{reviewed.words}.</p>
          </div>
          <Button
            onClick={() => navigate(href("reviewed", {}, { from: "setup" }))}
          >
            See the list
          </Button>
        </div>
      )}
      <Looking>
        {!reviewed.none && (
          <p>Chai checks most reviewed sources every 30 minutes.</p>
        )}
      </Looking>
      <div className="stack">
        {entries.isPending ? (
          <Waiting>Reading your job titles.</Waiting>
        ) : (
          <FirstSearches
            jobs={
              fromCv(entries.data ?? [], "")?.jobs.map((job) => job.title) ?? []
            }
            other={<TextButton onClick={() => navigate(NEXT)}>Skip</TextButton>}
          />
        )}
        <NamesOffer setup />
      </div>
      <div className="ch-acts">
        <a className="ch-link" href={href("names", {}, { from: "setup" })}>
          More job titles
        </a>
        <TextButton
          onClick={() =>
            navigate(href("source", {}, { from: "setup", kind: "company" }))
          }
        >
          Follow a company
        </TextButton>
        <details>
          <summary className="ch-link">I have one job already</summary>
          <Button onClick={addFirstJob}>Add a job</Button>
        </details>
      </div>
      <div className="foot">
        <Button
          onClick={() =>
            navigate(href("setup", {}, { step: "about", ask: "who" }))
          }
        >
          Back
        </Button>
      </div>
    </>
  );
}
