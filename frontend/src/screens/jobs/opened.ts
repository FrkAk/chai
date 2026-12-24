// What only an opened job reads and writes: its history, its notes and the job
// it may be a duplicate of.
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api, call, readRows } from "../../api/client";
import { once, useApiMutation } from "../../query/mutation";
import { jobKeys, noteDraft, readJob } from "./data";
import { sourceName } from "../sources/labels";
import { sourceLabel, type Job } from "./model";

/**
 * Every note and recorded change of a job, pinned note first; read again when
 * the job changes.
 */
export function useTimeline(job: Job) {
  return useQuery({
    queryKey: jobKeys.timeline(job),
    placeholderData: keepPreviousData,
    queryFn: ({ signal }) =>
      readRows(Number.POSITIVE_INFINITY, (limit, offset) =>
        call(
          api.GET("/api/v1/jobs/{job_id}/timeline", {
            params: { path: { job_id: job.id }, query: { limit, offset } },
            signal,
          }),
        ),
      ),
  });
}

/** Whether a person or a program added a job, and no source found it. */
export const addedHere = (job: Job) =>
  sourceLabel(job) === sourceName("manual");

/** Who added an ad that no source found, if chai recorded it. */
export function addedBy(posting?: Job["postings"][number]) {
  const by = posting?.added_by;
  if (by === "owner") return "You added it";
  return by?.startsWith("agent:")
    ? `${by.slice(6) || "An agent or script"} added it`
    : "";
}

/** Add the note that is a draft of a job. */
export function useAddNote(jobId: string) {
  return useApiMutation({
    touches: ["jobs", "notes"],
    mutationFn: (note: { body: string; pinned: boolean }) =>
      once(noteDraft(jobId), (idempotency_key) =>
        call(
          api.POST("/api/v1/jobs/{job_id}/notes", {
            params: { path: { job_id: jobId } },
            body: { ...note, idempotency_key },
          }),
        ),
      ),
  });
}

/** The candidate group a possible duplicate belongs to, with its reasons. */
export function useDuplicate(jobId: string, otherId: string | null) {
  const other = useQuery({
    queryKey: jobKeys.one(otherId ?? ""),
    enabled: !!otherId,
    queryFn: ({ signal }) => readJob(otherId!, signal),
    retry: false,
  });
  const group = useQuery({
    queryKey: jobKeys.duplicate(jobId),
    enabled: !!otherId,
    queryFn: ({ signal }) =>
      call(
        api.GET("/api/v1/jobs/duplicates", {
          params: { query: { job_id: jobId, min_confidence: 0, limit: 1 } },
          signal,
        }),
      ),
  });
  const members = group.data?.items[0];
  const item = members?.items.find((entry) => entry.id === otherId) as
    { reasons?: unknown } | undefined;
  return { other: other.data, reasons: item?.reasons ?? members?.reasons };
}
