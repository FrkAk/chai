// The whole profile as the pages of this area read it: each entry with its lines,
// its files and what is left to check of it.
import type { MouseEvent } from "react";
import { focusPage, onceGone } from "../../shell/Main";
import {
  useEntries,
  useEntryFiles,
  useHighlights,
  useProfile,
  type Entry,
  type EntryFile,
  type Highlight,
} from "./data";
import { byPosition, factsToCheck, groups, type Fact } from "./model";

/** An entry with everything that belongs to it. */
export interface CvRecord {
  entry: Entry;
  lines: Highlight[];
  files: EntryFile[];
  checks: Fact[];
}

/** The entries in their order, each with what belongs to it. */
export function recordsOf(
  entries: Entry[],
  highlights: Highlight[],
  files: EntryFile[],
): CvRecord[] {
  const linesOf = groups(byPosition(highlights), (line) => line.career_id);
  const filesOf = groups(files, (file) => file.owner_id);
  return byPosition(entries).map((entry) => {
    const lines = linesOf.get(entry.id) ?? [];
    return {
      entry,
      lines,
      files: filesOf.get(entry.id) ?? [],
      checks: factsToCheck(entry, lines),
    };
  });
}

/** Read the profile. Without `cv` it is on its way, or it could not be read. */
export function useCv() {
  const profile = useProfile();
  const entries = useEntries();
  const highlights = useHighlights();
  const files = useEntryFiles();
  const failed = [profile, entries, highlights, files].filter(
    (read) => read.isError,
  );
  return {
    cv: profile.data &&
      entries.data &&
      highlights.data && {
        profile: profile.data,
        records: recordsOf(entries.data, highlights.data, files.data ?? []),
      },
    failed: failed.length > 0,
    trying: failed.some((read) => read.isFetching),
    /** Read again what failed, and keep the focus when its button goes. */
    retry(event: MouseEvent) {
      onceGone(event.currentTarget, focusPage);
      failed.forEach((read) => void read.refetch());
    },
  };
}
