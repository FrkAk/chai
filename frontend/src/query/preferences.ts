// What I look for and How to write for me: the five sections of statements and
// the settings beside them (spoken languages, country, no-reply period), read and
// written through the generated client.
import { useQuery } from "@tanstack/react-query";
import { api, call, type Schema } from "../api/client";
import { useApiMutation } from "./mutation";

export type SectionName =
  "looking_for" | "ruled_out" | "facts" | "writing" | "working_with_me";
export type Scope = "all" | "cv" | "letter";
export type Statement = Schema<"PreferenceItem">;
export type Section = Schema<"PreferenceSection">;
export type Settings = Schema<"Settings">;

const preferenceKeys = {
  all: ["preferences"] as const,
  /** New jobs, and how many require a language the owner does not speak. */
  unspoken: ["jobs", "count", { triage: "new", unspoken: true }] as const,
};

export function usePreferences(refetchInterval?: number) {
  return useQuery({
    ...(refetchInterval && { refetchInterval }),
    queryKey: preferenceKeys.all,
    queryFn: ({ signal }) => call(api.GET("/api/v1/preferences", { signal })),
  });
}

/** "would hide n of the m new jobs": what the filter in Jobs does, read live. */
export function useUnspokenNewJobs(enabled: boolean) {
  const query = useQuery({
    queryKey: preferenceKeys.unspoken,
    enabled,
    queryFn: ({ signal }) =>
      call(
        api.GET("/api/v1/jobs", {
          params: {
            query: { triage: "new", limit: 1, hide_unspoken_required: false },
          },
          signal,
        }),
      ),
  });
  const report = query.data?.unspoken_required as
    { count?: number } | null | undefined;
  return query.data
    ? { hidden: report?.count ?? 0, total: query.data.total }
    : null;
}

/** Replace the sentences of a section, if nobody changed it since that version. */
export const writeSection = (
  section: SectionName,
  body: Schema<"PreferencesUpdate">,
) =>
  call(
    api.PUT("/api/v1/preferences/{section}", {
      params: { path: { section } },
      body,
    }),
  );

export type SectionWrite = Omit<
  Schema<"PreferencesUpdate">,
  "expected_version"
> & {
  section: SectionName;
  version: number;
};

/** Save a whole section with its version (preferences_update). */
export function useSectionWrite() {
  return useApiMutation({
    // The facts of the person count in the check of a CV or letter, the job
    // titles in the order of the new jobs.
    touches: ["preferences", "documents", "jobs"],
    mutationFn: ({ section, version, ...body }: SectionWrite) =>
      writeSection(section, { expected_version: version, ...body }),
  });
}

/** Make a rule that a program wrote one of the person's, or remove it. */
export function useDecideRule() {
  return useApiMutation({
    touches: ["preferences"],
    mutationFn: (body: Schema<"RuleDecision">) =>
      call(api.POST("/api/v1/preferences/working_with_me/decision", { body })),
  });
}

/** Change the spoken languages, the country or the no-reply period. */
export function useSaveSettings() {
  return useApiMutation({
    touches: ["preferences", "settings", "jobs"],
    mutationFn: (patch: Schema<"SettingsUpdate">) =>
      call(api.PATCH("/api/v1/settings", { body: patch })),
  });
}
