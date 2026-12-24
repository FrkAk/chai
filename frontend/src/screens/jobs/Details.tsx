import type { ReactNode } from "react";
import { Field, Input, Textarea } from "../../ui/Field";
import type { Job } from "./model";
import "./jobs.css";

const KEYS = ["title", "company", "location", "url", "posting"] as const;
type Key = (typeof KEYS)[number];
/** The details of a job a person can write, as they stand in a form. */
export type Draft = Record<Key, string>;
export const EMPTY = Object.fromEntries(KEYS.map((key) => [key, ""])) as Draft;
export const draftOf = (job: Job) =>
  Object.fromEntries(KEYS.map((key) => [key, job[key]])) as Draft;
export const NAMES: Draft = {
  title: "Job title",
  company: "Company",
  location: "Place",
  url: "Address of the ad",
  posting: "Text of the ad",
};

/** The fields for the details of a job, to write or to put right. */
export function Details({
  draft,
  onChange,
  companyNeeded,
  titleNeeded,
  address,
  error,
  readOnly,
}: {
  draft: Draft;
  onChange: (draft: Draft) => void;
  /** Whether the company was known: then it can be changed, not removed. */
  companyNeeded?: boolean;
  /** Whether the job is there already: it cannot lose its title. */
  titleNeeded?: boolean;
  /** With the address too, and what is wrong with it. */
  address?: { error?: ReactNode; hint?: ReactNode };
  /** Why the details were not kept. */
  error?: ReactNode;
  /** While they are being kept. */
  readOnly?: boolean;
}) {
  /** The control of one detail. */
  const field = (key: Key) => ({
    value: draft[key],
    readOnly,
    onChange: ({ target }: { target: { value: string } }) =>
      onChange({ ...draft, [key]: target.value }),
  });
  return (
    <>
      <Field
        label={NAMES.title}
        hint={
          !titleNeeded &&
          !draft.title.trim() &&
          "Without one it is called “Untitled opportunity”."
        }
      >
        <Input
          required={titleNeeded}
          autoFocus
          maxLength={400}
          data-focus
          {...field("title")}
        />
      </Field>
      <div className="cols pair">
        <Field label={NAMES.company}>
          <Input
            required={companyNeeded}
            maxLength={300}
            {...field("company")}
          />
        </Field>
        <Field label={NAMES.location}>
          <Input maxLength={500} {...field("location")} />
        </Field>
      </div>
      {address && (
        <Field label={NAMES.url} {...address}>
          <Input type="url" maxLength={4000} {...field("url")} />
        </Field>
      )}
      <Field
        label={NAMES.posting}
        hint={
          draft.posting.trim()
            ? "Paste the whole text if a part is missing."
            : "Without the text, AI cannot check this job. You can add it later."
        }
        error={error}
      >
        <Textarea rows={4} maxLength={200000} {...field("posting")} />
      </Field>
    </>
  );
}
