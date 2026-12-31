// What the first steps write, each an existing operation: career_profile,
// preferences_update and settings_update.
import { useIsMutating } from "@tanstack/react-query";
import { useState } from "react";
import { api, call, type Schema } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { writeSection } from "../../query/preferences";
import { dropDraft, hasDraft, keepDraft, readDraft } from "../../ui/drafts";
import {
  saveAnswers,
  type Answer,
  type Draft,
  type Field,
  type Saved,
} from "./answers";
import { cityDraft, type CityDraft } from "../sources/city";
import { alsoRuledOut, answered, sectionOf } from "./model";

const KEY = ["first-steps"];

/** Keep the version with the words so a refresh can show both sides of a clash. */
export function useAnswer(
  field: Field,
  current: Saved,
  { busy, error }: { busy: boolean; error: Error | null },
) {
  const key = `first-steps:answer:${field}`;
  const [openedDraft, setDraft] = useState(() =>
    readDraft(key, { ...current, was: current.text }),
  );
  // A save started before Skip can finish after the question opens again.
  const draft = hasDraft(key) ? openedDraft : null;
  // A restored draft can be compared on entry. If the record changes under
  // an open form, the first press still checks the version they edited.
  const [opened] = useState(current.version);
  const shown = opened === current.version || !!error;
  // The next write may still be running when the person edits this one again.
  const [kept, setKept] = useState<Saved>();
  const saved = kept && kept.version > current.version ? kept : current;

  /** Even a return to the old value can be a new edit while saving. */
  function change(text: string) {
    const next =
      busy || text !== saved.text
        ? {
            text,
            was: draft?.was ?? saved.text,
            version: draft?.version ?? saved.version,
          }
        : null;
    if (next) keepDraft(key, next);
    else dropDraft(key);
    setDraft(next);
  }

  /** Follow the confirmed value until the queries catch up. */
  function confirmed(result: Saved, since: Draft | null) {
    setKept(result);
    setDraft(since);
  }
  return {
    field,
    key,
    saved,
    draft,
    shown,
    text: draft?.text ?? saved.text,
    change,
    confirmed,
  };
}

/** Write one field, preserving the other sentences in the latest section. */
async function write(
  preferences: Schema<"Preferences">,
  field: Field,
  text: string,
  expected_version: number,
): Promise<Saved> {
  switch (field) {
    case "name": {
      const profile = await call(
        api.PATCH("/api/v1/career/profile", {
          body: { expected_version, name: text },
        }),
      );
      return { text: profile.name, version: profile.version };
    }
    case "city": {
      const { picked, km }: CityDraft = JSON.parse(text);
      const settings = await call(
        api.PATCH("/api/v1/settings", {
          body: {
            expected_version,
            city: picked
              ? { id: picked.id, km: Number(km), distinguish: !!picked.hint }
              : null,
          },
        }),
      );
      return {
        text: JSON.stringify(cityDraft(settings.city)),
        version: settings.version,
      };
    }
    case "languages":
    case "country": {
      const settings = await call(
        api.PATCH("/api/v1/settings", {
          body:
            field === "country"
              ? { expected_version, country: text }
              : {
                  expected_version,
                  spoken_languages: text.split(" ").filter(Boolean),
                },
        }),
      );
      return {
        text:
          field === "country"
            ? settings.country
            : settings.spoken_languages.join(" "),
        version: settings.version,
      };
    }
    default: {
      const section = field === "ruledOut" ? "ruled_out" : "looking_for";
      const before = sectionOf(preferences, section)!;
      const body =
        field === "ruledOut"
          ? alsoRuledOut(before, text)
          : answered(before, field, text);
      const result = body
        ? await writeSection(section, { ...body, expected_version })
        : before;
      return {
        text: field === "ruledOut" ? "" : text,
        version: result.version,
      };
    }
  }
}

/** Keep an answer, one at a time also when the person goes back meanwhile. */
export function useSaveAnswer(preferences: Schema<"Preferences">) {
  const busy = useIsMutating({ mutationKey: KEY }) > 0;
  const [failure, setFailure] = useState<{ field: Field; kept?: Field }>();
  const saving = useApiMutation({
    mutationKey: KEY,
    touches: ["career", "documents", "jobs", "preferences", "settings"],
    mutationFn: (answers: Answer[]) =>
      saveAnswers(
        answers,
        (field, text, version) => write(preferences, field, text, version),
        (field, kept) => setFailure({ field, kept }),
      ),
  });
  return { ...saving, busy, failure };
}
