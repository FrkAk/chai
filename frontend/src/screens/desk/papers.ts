// The CV and the letter of an application, as every view of the desk reads
// them: the current version of each with its files and text.
import { download, save, type Schema } from "../../api/client";
import {
  useRevision,
  useRevisions,
  type Application,
  type Revision,
} from "../applications/data";
import { wasSent } from "../applications/list";
import { isPdf } from "../../ui/files";
import { currentOf } from "./queue";

export type Kind = "cv" | "letter";
export const KIND_LABEL = {
  cv: "CV",
  letter: "Letter",
} as const satisfies Record<Kind, string>;
export type StoredFile = Schema<"WorkspaceFile">;

export const pdfOf = (revision?: Revision | null) =>
  revision?.files?.find(isPdf) ?? null;

/** A revision can be reserved long before its PDF arrives. */
export function hereAtSending(paper: Revision, sent?: string | null) {
  const file = pdfOf(paper);
  return sent && file ? wasSent(file.created_at, sent) : undefined;
}

/** What is known about a version added after sending. */
export const later = (paper: Revision, sent?: string | null) =>
  hereAtSending(paper, sent) === false ? ", added after you sent it" : "";

/** Prefer the papers that were here at sending. A day without a time can be ambiguous. */
export function useCurrentDocuments(
  applicationId: string,
  sent?: string | null,
) {
  const list = useRevisions(applicationId, !!sent);
  const all = list.data?.items ?? [];
  // What chai has just put together waits until the person uses it.
  const items = all.filter(({ proposed }) => !proposed);
  const then = sent
    ? items.filter((paper) => {
        const when = hereAtSending(paper, sent);
        // Keep a same-day candidate without claiming it was the one sent.
        return when === true || when === null;
      })
    : items;
  /** The current version if no paper was here when it was sent. */
  const selected = (kind: Kind) =>
    currentOf(then, kind) ?? currentOf(items, kind);
  const papers = { cv: selected("cv"), letter: selected("letter") };
  const cvId = papers.cv?.id;
  const letterId = papers.letter?.id;
  const cv = useRevision(cvId);
  const letter = useRevision(letterId);
  const reads = [list, ...(cvId ? [cv] : []), ...(letterId ? [letter] : [])];
  // A failed read keeps what an earlier one returned.
  const failed = reads.filter((read) => !read.isSuccess && !read.isLoading);
  return {
    loading:
      list.isLoading ||
      (!!cvId && cv.isLoading) ||
      (!!letterId && letter.isLoading),
    /** Whether what is here may be out of date or missing: say nothing about it. */
    failed: failed.length > 0,
    // The list too: a revision removed meanwhile is no longer in it.
    retry: () =>
      new Set([list, ...failed]).forEach((read) => void read.refetch()),
    /** Whether a document, or that there is none, is known from its last read. */
    known: {
      cv: list.isSuccess && (!cvId || cv.isSuccess),
      letter: list.isSuccess && (!letterId || letter.isSuccess),
    },
    /** Whether the versions are known, if only from an earlier read. */
    listed: !!list.data,
    revisions: items,
    // A closed desk can still show the source text of an unfinished paper.
    tabs: (["cv", "letter"] as const).filter(
      (kind) =>
        papers[kind]?.complete ||
        (sent !== undefined && papers[kind]?.text_from === "tex"),
    ),
    cv: cvId ? (cv.data ?? null) : null,
    letter: letterId ? (letter.data ?? null) : null,
  };
}
export type Current = ReturnType<typeof useCurrentDocuments>;

/** The papers that are needed or here, the CV first. One whose PDF never came is not here. */
export const papersOf = (app: Application, current: Current) =>
  (["cv", "letter"] as const).filter(
    (kind) =>
      currentOf(current.revisions, kind)?.complete ||
      app.required_documents.includes(kind),
  );

/** "CV" inside a sentence, and "letter". */
export const wordOf = (kind: Kind) => (kind === "cv" ? "CV" : "letter");

/** That nothing is missing, without a word about what the ad asks for. */
export const allHere = (kinds: Kind[]) =>
  kinds.length === 1
    ? `Your ${wordOf(kinds[0])} is here.`
    : "Everything is here.";

/** Download a revision's file with the session, under the name the server gives it. */
export async function downloadFile(file: StoredFile) {
  const result = await download(`${file.url}?inline=false`);
  save(result.blob, result.filename || file.name);
}
