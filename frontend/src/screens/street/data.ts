// The reads of Street, through the generated client and Query.
import { useQuery } from "@tanstack/react-query";
import { api, call, MAX_ROWS, readRows } from "../../api/client";
import { stageOf, type ApplicationRow } from "../applications/words";
import {
  jobCountsKey,
  POLL_MS,
  queryClient,
  untilRead,
} from "../../query/query";
import { useLocalDay } from "../../ui/useLocalDay";
import { isJudged } from "../jobs/summary";

/**
 * The buildings and both lists on Street come from the same read.
 * The Desk keeps its own order. A list of several pages is read again only on focus and after a write.
 */
export const useApplications = (sort: "oldest" | "activity" = "oldest") =>
  useQuery({
    queryKey: ["applications", "list", { sort }],
    ...(sort === "activity" && { gcTime: 0 }),
    queryFn: async ({ signal, queryKey }) => {
      const page = await readRows(Number.POSITIVE_INFINITY, (limit, offset) =>
        call(
          api.GET("/api/v1/applications", {
            params: { query: { sort, limit, offset } },
            signal,
          }),
        ),
      );
      // Keep the places from opening Street while polling for changes.
      const before = queryClient.getQueryData<typeof page>(queryKey);
      if (before && sort === "activity") {
        const place = new Map(before.items.map(({ id }, i) => [id, i]));
        page.items.sort(
          (a, b) =>
            (place.get(a.id) ?? Infinity) - (place.get(b.id) ?? Infinity),
        );
      }
      return page;
    },
    refetchInterval: (query) =>
      (query.state.data?.total ?? 0) > MAX_ROWS ? untilRead(query) : POLL_MS,
  });

/** How many of the new jobs stand beside the street. */
const SHOWN = 2;

/** Read only a list whose own counts agree with the group we asked for. */
async function readNewJobs(signal: AbortSignal) {
  // A first verdict may arrive between the requests for the two groups.
  for (const list of ["relevant", "all", "relevant"]) {
    const relevant = list === "relevant";
    const page = await call(
      api.GET("/api/v1/jobs", {
        params: {
          query: {
            triage: "new",
            include_counts: true,
            verdict: relevant ? "relevant" : undefined,
            sort: "best",
            limit: SHOWN,
          },
        },
        signal,
      }),
    );
    const { verdicts, new: total } = page.counts!;
    const judged = isJudged(verdicts);
    if (total && judged !== relevant) continue;
    queryClient.setQueryData(jobCountsKey, page.counts);
    return { ...page, judged, verdicts };
  }
  // Let Query retry if the last verdict also disappeared during those reads.
  throw new Error("The new job groups changed while loading.");
}

/**
 * The new jobs worth a look, best first. Before the first check all new ones,
 * those with a title like the person's first.
 */
export const useNewJobs = () =>
  useQuery({
    queryKey: ["jobs", "street"],
    refetchInterval: POLL_MS,
    queryFn: ({ signal }) => readNewJobs(signal),
  });

/** How many new jobs came since yesterday. */
export function useSinceYesterday() {
  const yesterday = new Date(useLocalDay());
  yesterday.setDate(yesterday.getDate() - 1);
  const created_since = yesterday.toISOString();
  return useQuery({
    queryKey: ["jobs", "count", { triage: "new", created_since }],
    refetchInterval: POLL_MS,
    queryFn: async ({ signal }) =>
      (
        await call(
          api.GET("/api/v1/jobs", {
            params: { query: { triage: "new", created_since, limit: 1 } },
            signal,
          }),
        )
      ).total,
  });
}

/**
 * Whether an agent wrote a brief for the interview: a note on the application
 * that calls itself one in its first line.
 */
export const useHasBrief = (app: ApplicationRow) =>
  useQuery({
    queryKey: ["applications", "timeline", app.id, "brief"],
    enabled: stageOf(app) === "interview",
    queryFn: async ({ signal }) =>
      (
        await call(
          api.GET("/api/v1/applications/{application_id}/timeline", {
            params: {
              path: { application_id: app.id },
              query: { kinds: ["note"], who: ["agent"], scope: "application" },
            },
            signal,
          }),
        )
      ).items.some(({ note }) =>
        /\bbrief/i.test(String(note?.body).split("\n", 1)[0]),
      ),
  }).data ?? false;
