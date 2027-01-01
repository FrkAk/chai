// Profile reads and writes contact details, career entries, highlights and
// the entries' files through the generated client.
import { useQuery } from "@tanstack/react-query";
import { api, call, type Schema } from "../../api/client";
import { queryClient } from "../../query/query";
import { shellKeys } from "../../query/shell";

export type Profile = Schema<"Profile">;
export type Entry = Schema<"CareerEntry">;
export type Highlight = Schema<"Highlight">;
export type EntryFile = Schema<"WorkspaceFile">;
type EntryInput = Schema<"EntryCreate">;

export const keys = {
  profile: shellKeys.profile,
  entries: ["career", "entries"] as const,
  highlights: ["career", "highlights"] as const,
  files: ["files", "career"] as const,
};

const PAGE = 200;

/** Every page of a list (the API returns at most 200 per page). */
async function everything<Item>(
  read: (offset: number) => Promise<{ items: Item[]; total: number }>,
) {
  const items: Item[] = [];
  for (let offset = 0; ; offset += PAGE) {
    const page = await read(offset);
    items.push(...page.items);
    if (!page.items.length || items.length >= page.total) return items;
  }
}

export function useProfile() {
  return useQuery({
    queryKey: keys.profile,
    queryFn: ({ signal }) =>
      call(api.GET("/api/v1/career/profile", { signal })),
  });
}

/** Read Profile in its displayed order. Refresh the language buttons on each opening. */
export function useEntries(kind?: "language") {
  return useQuery({
    queryKey: kind ? [...keys.entries, kind] : keys.entries,
    ...(kind && { gcTime: 0, staleTime: 0 }),
    queryFn: ({ signal }) =>
      everything((offset) =>
        call(
          api.GET("/api/v1/career/entries", {
            params: { query: { kind, summary: !!kind, limit: PAGE, offset } },
            signal,
          }),
        ),
      ),
  });
}

export function useHighlights() {
  return useQuery({
    queryKey: keys.highlights,
    queryFn: ({ signal }) =>
      everything((offset) =>
        call(
          api.GET("/api/v1/career/highlights", {
            params: { query: { summary: false, limit: PAGE, offset } },
            signal,
          }),
        ),
      ),
  });
}

export function useEntryFiles() {
  return useQuery({
    queryKey: keys.files,
    queryFn: ({ signal }) =>
      everything((offset) =>
        call(
          api.GET("/api/v1/files", {
            params: {
              query: { owner_type: "career", limit: PAGE, offset },
            },
            signal,
          }),
        ),
      ),
  });
}

/** The records as the cache has them now (after a refetch, the newest). */
export const cached = {
  /** An unsuccessful refetch leaves the previous data in the cache. */
  entryInvalidated: () =>
    [keys.entries, keys.highlights].some(
      (key) => queryClient.getQueryState(key)?.isInvalidated,
    ),
  profile: () => queryClient.getQueryData<Profile>(keys.profile),
  entries: () => queryClient.getQueryData<Entry[]>(keys.entries) ?? [],
  highlights: () =>
    queryClient.getQueryData<Highlight[]>(keys.highlights) ?? [],
  files: () => queryClient.getQueryData<EntryFile[]>(keys.files) ?? [],
};

export const writes = {
  profile: (body: Schema<"ProfileUpdate">) =>
    call(api.PATCH("/api/v1/career/profile", { body })),
  createEntry: (body: EntryInput) =>
    call(api.POST("/api/v1/career/entries", { body })),
  updateEntry: (id: string, body: Schema<"EntryUpdate">) =>
    call(
      api.PATCH("/api/v1/career/entries/{career_id}", {
        params: { path: { career_id: id } },
        body,
      }),
    ),
  deleteEntry: (id: string, version: number) =>
    call(
      api.DELETE("/api/v1/career/entries/{career_id}", {
        params: {
          path: { career_id: id },
          query: { expected_version: version },
        },
      }),
    ),
  join: (items: Schema<"JobProject">[]) =>
    call(api.POST("/api/v1/career/entries/join", { body: { items } })),
  undoJoin: (id: string) =>
    call(
      api.POST("/api/v1/career/entries/{career_id}/join/undo", {
        params: { path: { career_id: id } },
      }),
    ),
  createHighlight: (body: Schema<"HighlightCreate">) =>
    call(api.POST("/api/v1/career/highlights", { body })),
  updateHighlight: (id: string, body: Schema<"HighlightUpdate">) =>
    call(
      api.PATCH("/api/v1/career/highlights/{highlight_id}", {
        params: { path: { highlight_id: id } },
        body,
      }),
    ),
  deleteHighlight: (id: string, version: number) =>
    call(
      api.DELETE("/api/v1/career/highlights/{highlight_id}", {
        params: {
          path: { highlight_id: id },
          query: { expected_version: version },
        },
      }),
    ),
  review: (items: Schema<"ReviewItem">[]) =>
    call(api.PATCH("/api/v1/career/review", { body: { items } })),
  deleteFile: (id: string, version: number) =>
    call(
      api.DELETE("/api/v1/files/{file_id}", {
        params: { path: { file_id: id }, query: { expected_version: version } },
      }),
    ),
  import: (body: Schema<"CareerImport">) =>
    call(api.POST("/api/v1/career/import", { body })),
};

/** The place of an entry, kept in its metadata as `location`. */
export const placeOf = (entry: Pick<Entry, "metadata">) => {
  const value = entry.metadata?.location;
  return typeof value === "string" ? value : "";
};
