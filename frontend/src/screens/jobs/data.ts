// Jobs: its reads and writes over the generated client. Keys start
// with the resource: ["jobs", "list", query], ["jobs", "one", id]. Every
// write touches jobs and applications (shortlisting starts one) and stats.
import { useEffect, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  api,
  ApiError,
  call,
  MAX_ROWS,
  readRows,
  type Schema,
} from "../../api/client";
import { isRefusal } from "../../api/refusal";
import { isConflict, useApiMutation } from "../../query/mutation";
import {
  jobCountsKey,
  POLL_MS,
  queryClient,
  untilRead,
  type Resource,
} from "../../query/query";
import { useCollection } from "../../query/collection";
import { useStartNotice } from "../sources/StartNotice";
import { href, navigate } from "../../shell/router";
import { forgetDraft } from "../../ui/drafts";
import { isOffline } from "../../ui/Frame";
import { dayStart, isoDay } from "../../ui/format";
import type { SlipAction } from "../../ui/Slip";
import {
  stateOf,
  type Action,
  type Job,
  type JobSummary,
  type ListQuery,
} from "./model";

const TOUCHES: Resource[] = ["jobs", "applications", "stats"];

export const jobKeys = {
  list: (query: ListQuery) => ["jobs", "list", query] as const,
  one: (id: string) => ["jobs", "one", id] as const,
  facets: (query: ListQuery) => ["jobs", "facets", query] as const,
  duplicate: (id: string) => ["jobs", "duplicates", id] as const,
  timeline: (job: JobSummary) =>
    ["jobs", "timeline", job.id, stateOf(job)] as const,
  search: (q: string) => ["jobs", "search", "merge", q] as const,
};

/** An empty note, and the names of what is typed about a job and not kept. */
export const NOTE = { body: "", pinned: false };
export const noteDraft = (id: string) => `job-note:${id}`;
/** The corrected details, with the version they were written against. */
export const detailsDraft = (id: string) => `job-details:${id}`;
/** Why these jobs were put aside, typed and not saved. */
export const reasonDraft = (jobs: { id: string }[]) =>
  `job-reason:${jobs.map(({ id }) => id).join()}`;
/** Forget what was typed about a job that is deleted for good. */
export function forgetTyped(id: string) {
  forgetDraft(noteDraft(id));
  forgetDraft(detailsDraft(id));
  forgetDraft(reasonDraft([{ id }]));
}

// A local chai can answer even when the browser reports no internet. Retry
// failed reads on reconnect when the service really was out of reach.
export const newJobReads = {
  networkMode: "always",
  refetchOnReconnect: true,
} as const;

/** A fetch that waits for its next try, with how the ones before ended. */
interface Waiting {
  result?: { attempt_history?: { reason?: string | null }[] } | null;
}

/** The next visit, with a way to Start or a retry time if there was no internet. */
export function useVisits() {
  const { data, isError } = useCollection();
  const start = useStartNotice();
  const waiting = !!data?.queued_tasks;
  const fetches = useQuery({
    ...newJobReads,
    queryKey: ["collection", "fetches"],
    enabled: waiting,
    queryFn: async ({ signal }) => {
      const { fetches } = await call(
        api.GET("/api/v1/collection", {
          params: { query: { include: ["fetches"] } },
          signal,
        }),
      );
      return ((fetches?.queued as Waiting[] | undefined) ?? []).some(
        ({ result }) =>
          result?.attempt_history?.at(-1)?.reason === "network_unavailable",
      );
    },
    refetchInterval: POLL_MS,
  });
  const retry = waiting && fetches.data ? (data.next_run_at ?? null) : null;
  const paused = start && data && (!data.enabled || !data.enabled_sources);
  return {
    data,
    isError,
    start: data && !paused ? start : null,
    paused,
    retry,
  };
}

/**
 * The jobs of each tab and group without any filter: whether New has groups,
 * and the counts to show until those of a list arrive. An unfiltered list
 * writes the counts it brings here, so they are only `asked` for beside a
 * filtered one, or before there is a list.
 */
export function useJobCounts(asked: boolean) {
  return useQuery({
    ...newJobReads,
    queryKey: jobCountsKey,
    enabled: asked,
    staleTime: 0,
    queryFn: async ({ signal }) =>
      (
        await call(
          api.GET("/api/v1/jobs", {
            params: {
              query: { triage: "new", limit: 1, include_counts: true },
            },
            signal,
          }),
        )
      ).counts ?? null,
    refetchInterval: POLL_MS,
  });
}

/** How many of the new jobs were found since yesterday began. */
export function useFreshCount() {
  const now = new Date();
  const yesterday = dayStart(
    isoDay(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1)),
  );
  return useQuery({
    queryKey: ["jobs", "count", { since: yesterday }],
    queryFn: async ({ signal }) =>
      (
        await call(
          api.GET("/api/v1/jobs", {
            params: {
              query: { triage: "new", limit: 1, created_since: yesterday },
            },
            signal,
          }),
        )
      ).total,
    refetchInterval: POLL_MS,
  }).data;
}

/** The first rows of a list, with the counts for the same filters. */
export function useJobList(
  query: ListQuery,
  { enabled, filtered }: { enabled: boolean; filtered: boolean },
) {
  const list = useQuery({
    ...(query.triage === "new" && newJobReads),
    queryKey: jobKeys.list(query),
    enabled,
    queryFn: async ({ signal }) => {
      const page = await readRows(query.limit ?? MAX_ROWS, (limit, offset) =>
        call(
          api.GET("/api/v1/jobs", {
            params: {
              // The counts come with the first page.
              query: {
                ...query,
                limit,
                offset,
                include_counts: !offset && query.include_counts,
              },
            },
            signal,
          }),
        ),
      );
      if (!filtered && !query.unclear)
        queryClient.setQueryData(jobCountsKey, page.counts);
      return page;
    },
    refetchInterval: POLL_MS,
    // Another filter keeps the rows until the next ones arrive; another group
    // starts empty, so its name never stands over other jobs.
    placeholderData: (previous, before) => {
      const from = before?.queryKey[2];
      return from?.triage === query.triage &&
        from?.verdict === query.verdict &&
        from?.unclear === query.unclear &&
        from?.dismissed_by === query.dismissed_by
        ? previous
        : undefined;
    },
  });
  // Keep the new jobs in place through one job and Back. Once Jobs closes,
  // its old first row must not be the chosen one while the next visit loads.
  useEffect(
    () => () => {
      queryClient.removeQueries({
        queryKey: jobKeys.list({ triage: "new" }),
        type: "inactive",
      });
      queryClient.removeQueries({ queryKey: jobCountsKey, type: "inactive" });
    },
    [],
  );
  return list;
}

/** Whether a job was forgotten, or merged into another one. */
export const isGone = (error: unknown): error is ApiError =>
  error instanceof ApiError && error.status === 404;

export const readJob = (id: string, signal?: AbortSignal) =>
  call(
    api.GET("/api/v1/jobs/{job_id}", {
      params: { path: { job_id: id } },
      signal,
    }),
  );

/** A row as a job in full: what it does not hold is empty, or as `known`. */
const fromRow = (
  row: JobSummary,
  known: Partial<Job> = { posting: "", overrides: {}, postings: [] },
) =>
  ({
    ...known,
    ...row,
    signals: { ...row.signals, evidence: [] },
    verdict: row.verdict && {
      ...row.verdict,
      quotes: [],
      against: "",
      rules_out: [],
      rows: [],
    },
  }) as Job;

/**
 * A job in full. While it loads, the row it was chosen from stands in, so
 * moving to the next job shows its title at once. It is read again when the
 * row says that it changed, until both agree, and by itself while no list
 * holds its row. `behind` says that this failed: the job is then as its row
 * has it, without the evidence of the verdict it had before. `gone` says that
 * there is no such job any more, whatever was read of it before.
 */
export function useJob(id: string, row?: JobSummary) {
  const listed = row && stateOf(row);
  const query = useQuery<Job>({
    queryKey: jobKeys.one(id),
    enabled: !!id,
    queryFn: ({ signal }) => readJob(id, signal),
    refetchInterval: (query) =>
      query.state.data && stateOf(query.state.data) === listed
        ? untilRead(query)
        : POLL_MS,
    placeholderData: row && fromRow(row),
  });
  const { data, isPlaceholderData } = query;
  const read = data && !isPlaceholderData ? stateOf(data) : listed;
  const differs = !!listed && listed !== read;
  useEffect(() => {
    if (differs)
      void queryClient.invalidateQueries({ queryKey: jobKeys.one(id) });
  }, [id, listed, differs]);
  const gone = isGone(query.error);
  const behind = differs && query.isError;
  return {
    query,
    gone,
    behind,
    job: gone ? undefined : behind ? fromRow(row, data) : data,
  };
}

/** A job in full, from the cache when it is fresh. */
export const fetchJob = (id: string, staleTime = 10_000) =>
  queryClient.fetchQuery({
    queryKey: jobKeys.one(id),
    queryFn: ({ signal }) => readJob(id, signal),
    staleTime,
  });

/** Read a job before it is shown (the next row of the queue). */
export function prefetchJob(id: string) {
  if (!id) return;
  void queryClient.prefetchQuery({
    queryKey: jobKeys.one(id),
    queryFn: ({ signal }) => readJob(id, signal),
    staleTime: 30_000,
  });
}

/** A decision fails while offline: never held back and sent on reconnect. */
const ONLINE_ONLY = "always";

export type BulkAction = Schema<"JobBulk">["action"];
interface BulkVars {
  action: BulkAction;
  items: { id: string; version: number }[];
  reason?: string;
}

/** Why there is no result: only a refusal is sure to have changed nothing. */
export type Lost = "refused" | "offline" | "unknown";
export const lost = (error: unknown): Lost =>
  isRefusal(error) ? "refused" : "unknown";

/** The same change for the picked jobs of a page; one result per job. */
function useBulk() {
  return useApiMutation({
    touches: TOUCHES,
    networkMode: ONLINE_ONLY,
    mutationFn: async ({ action, items, reason }: BulkVars) => {
      if (isOffline()) return "offline";
      return call(
        api.POST("/api/v1/jobs/bulk", {
          signal: AbortSignal.timeout(60_000),
          body: {
            action,
            items: items.map((item) => ({
              id: item.id,
              expected_version: item.version,
            })),
            ...(reason ? { reason } : {}),
          },
        }),
      ).then((page) => page.items, lost);
    },
  });
}

/** Keep a job an agent marked as not fitting, or undo the Keep made at `expected_kept_at`. */
function useKeep() {
  return useApiMutation({
    touches: ["jobs"],
    networkMode: ONLINE_ONLY,
    mutationFn: ({ id, ...body }: { id: string } & Schema<"JobKeep">) =>
      call(
        api.POST("/api/v1/jobs/{job_id}/keep", {
          params: { path: { job_id: id } },
          body,
          signal: AbortSignal.timeout(30_000),
        }),
      ),
  });
}

/** What a decision did by its own answer, or why that is not known. */
type Outcome =
  | {
      /** The jobs as it left them: its Undo reverses exactly that. */
      done: JobSummary[];
      failed: { id?: string | null; code?: unknown }[];
      /** The id of its application, if one job was circled. */
      application?: unknown;
    }
  | Lost;

/** Send a decision on jobs as they were seen. Keep and its undo take one. */
export function useDecide() {
  const bulk = useBulk();
  const keep = useKeep();
  // What the last answers said, for a decision before the list is read again.
  // Only this screen's own writes count: a version read later may hold the
  // change of somebody else.
  const versions = useRef(new Map<string, number>());

  return async (
    action: Action,
    seen: JobSummary[],
    reason?: string,
  ): Promise<Outcome> => {
    if (action === "keep" || action === "unkeep") {
      const [job] = seen;
      try {
        const { verdict, group } = await keep.mutateAsync({
          id: job.id,
          ...(action === "keep"
            ? { kept: true }
            : { kept: false, expected_kept_at: job.verdict?.kept_at }),
        });
        return { done: [{ ...job, verdict, group }], failed: [] };
      } catch (error) {
        return isConflict(error) || isGone(error)
          ? { done: [], failed: [{ id: job.id, code: error.code }] }
          : lost(error);
      }
    }
    const jobs = seen.map((job) => ({
      ...job,
      version: Math.max(job.version, versions.current.get(job.id) ?? 0),
    }));
    const results = await bulk.mutateAsync({ action, items: jobs, reason });
    if (typeof results === "string") return results;
    for (const { id, version } of results)
      if (id && version) versions.current.set(id, version);
    const done = new Set(results.map((item) => item.ok && item.id));
    return {
      application:
        results.length === 1 ? results[0].result?.application_id : undefined,
      done: jobs
        .filter((job) => done.has(job.id))
        .map((job) => ({
          ...job,
          version: versions.current.get(job.id) ?? job.version,
        })),
      failed: results
        .filter((item) => !item.ok)
        .map(({ id, error }) => ({ id, code: error?.code })),
    };
  };
}

/** What a slip offers once one job was circled: the desk of that job. */
export const toItsDesk = (application: unknown): SlipAction[] =>
  typeof application === "string"
    ? [
        {
          label: "Open its desk",
          run: () => navigate(href("application", { id: application })),
        },
      ]
    : [];

/** Merge a job into another record of the same vacancy. */
export function useMerge() {
  return useApiMutation({
    touches: TOUCHES,
    networkMode: ONLINE_ONLY,
    mutationFn: (vars: { job: Job; target: JobSummary }) =>
      call(
        api.POST("/api/v1/jobs/{job_id}/merge", {
          params: { path: { job_id: vars.job.id } },
          body: {
            target_id: vars.target.id,
            expected_version: vars.job.version,
            target_version: vars.target.version,
          },
        }),
      ),
  });
}

/** Keep a possible duplicate apart: it is a different vacancy. */
export function useDistinct() {
  return useApiMutation({
    touches: ["jobs"],
    networkMode: ONLINE_ONLY,
    mutationFn: (vars: { id: string; otherId: string }) =>
      call(
        api.POST("/api/v1/jobs/{job_id}/distinct", {
          params: { path: { job_id: vars.id } },
          body: { other_id: vars.otherId },
        }),
      ),
  });
}

type JobPatch = Schema<"JobPatch">;
/** Correct a job's details, with the version that was read. */
export function useCorrect() {
  return useApiMutation({
    // An application shows the job's title and company, and the check of a CV or
    // letter compares it with the job.
    touches: ["jobs", "applications", "documents"],
    mutationFn: ({ id, ...patch }: JobPatch & { id: string }) =>
      call(
        api.PATCH("/api/v1/jobs/{job_id}", {
          params: { path: { job_id: id } },
          body: patch,
        }),
      ),
  });
}
