// Each write stands on its own, even when two answers share a question.
import { dropSent, keepDraft } from "../../ui/drafts.ts";
import type { Question } from "./model";

export type Field = Question | "city" | "country" | "ruledOut";
export interface Saved {
  text: string;
  version: number;
}
export interface Draft extends Saved {
  /** The saved words when the person started typing. */
  was: string;
}

export interface Answer {
  field: Field;
  key: string;
  saved: Saved;
  draft: Draft | null;
  shown: boolean;
  confirmed: (saved: Saved, draft: Draft | null) => void;
}

/** The words as they go to the server. Keep the untrimmed text in the draft. */
function words(field: Field, text: string) {
  return field === "work" || field === "place"
    ? text.trim().replace(/\s+/g, " ")
    : text.trim();
}

/** A different value to show before the person replaces it. */
export function clashes({ field, saved, draft }: Answer) {
  return (
    draft && draft.was !== saved.text && words(field, draft.text) !== saved.text
  );
}

/** Retire each sent draft before the next request, also after leaving the page. */
export async function saveAnswers(
  answers: Answer[],
  write: (field: Field, text: string, version: number) => Promise<Saved>,
  failed: (field: Field, kept?: Field) => void,
) {
  let kept: Field | undefined;
  let country: { before: number; after: number } | undefined;
  for (const answer of answers) {
    const { field, key, saved, draft } = answer;
    if (!draft) continue;
    let result = saved;
    const text = words(field, draft.text);
    if (text !== saved.text) {
      // Only a competing edit needs the version the person started from.
      const version =
        !answer.shown && clashes(answer) ? draft.version : saved.version;
      try {
        // Residence and city share the settings version. Advance only our own write.
        result = await write(
          field,
          text,
          field === "city" && country?.before === version
            ? country.after
            : version,
        );
        if (field === "country")
          country = { before: version, after: result.version };
        kept = field;
      } catch (error) {
        failed(field, kept);
        throw error;
      }
    }
    const since = dropSent(key, draft);
    if (since) {
      since.was = result.text;
      since.version = result.version;
      keepDraft(key, since);
    }
    answer.confirmed(result, since);
  }
}
