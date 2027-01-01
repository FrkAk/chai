import { useState, type FormEvent } from "react";
import type { Schema } from "../../api/client";
import { useLastMatching } from "../../query/shell";
import { useShell } from "../../shell/context";
import { href, navigate } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Choice } from "../../ui/Choice";
import { named, plural } from "../../ui/format";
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

type Way = "reviewed" | "company" | "search" | "job";
/** The button of each way. */
const GO: Record<Way, string> = {
  reviewed: "See the list",
  company: "Add the company",
  search: "Write the search",
  job: "Add a job",
};
/** How often chai looks there by itself, if the person changes nothing. */
const OFTEN: Record<Exclude<Way, "job">, string> = {
  reviewed: "into most of these pages every 30 minutes",
  company: "into this page every hour",
  search: "into these sites every 3 hours",
};
const NEXT = href("setup", {}, { step: "done" });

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

/** Where chai looks: one way now, the others any time later. */
export default function Places({
  city,
}: {
  city?: Schema<"SearchCity"> | null;
}) {
  const reviewed = useReviewed();
  const start = useLastMatching()?.before_start;
  const [picked, setPicked] = useState<Way>();
  const way = picked ?? (reviewed.none ? "company" : "reviewed");
  const { addFirstJob } = useShell();

  /** Go where the way begins. */
  function submit(event: FormEvent) {
    event.preventDefault();
    if (way === "reviewed")
      return navigate(href("reviewed", {}, { from: "setup" }));
    if (way === "search") return navigate(href("names", {}, { from: "setup" }));
    if (way === "job") return addFirstJob();
    navigate(href("source", {}, { from: "setup", kind: way }));
  }
  return (
    <form className="contents" noValidate onSubmit={submit}>
      <h1 className="ch-sign" tabIndex={-1}>
        Where should chai look?
      </h1>
      {city && <p>{within(city)}.</p>}
      <Choice<Way>
        label="Where should chai look?"
        value={way}
        onChange={setPicked}
        options={[
          ...(reviewed.none
            ? []
            : [
                {
                  value: "reviewed" as const,
                  label: "Start with our reviewed list",
                  hint: reviewed.words,
                },
              ]),
          {
            value: "company",
            label: "Follow a company I like",
            hint: "Paste the address of its careers page",
          },
          {
            value: "search",
            label: "Search job sites",
            hint: "Choose titles and a place on LinkedIn, Indeed, Glassdoor, Arbeitsagentur, Eleman.net or Kariyer.net",
          },
          {
            value: "job",
            label: "I have one job already",
            hint: "Paste its address or its text",
          },
        ]}
      />
      <NamesOffer setup />
      <Looking>
        {way !== "job" && (
          <p>
            {start ? "After Start, chai looks" : "Chai then looks"} {OFTEN[way]}
            , by itself.
          </p>
        )}
      </Looking>
      <div className="foot">
        <Button
          onClick={() =>
            navigate(href("setup", {}, { step: "about", ask: "who" }))
          }
        >
          Back
        </Button>
        <span className="ch-acts">
          <TextButton onClick={() => navigate(NEXT)}>Skip</TextButton>
          <Button main type="submit">
            {GO[way]}
          </Button>
        </span>
      </div>
    </form>
  );
}
