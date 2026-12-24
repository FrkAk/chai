// The jobs that left the list on screen: where each of them is now.
import { useCallback } from "react";
import {
  useQueries,
  type Query,
  type UseQueryResult,
} from "@tanstack/react-query";
import { POLL_MS } from "../../query/query";
import { isGone, jobKeys, newJobReads, readJob } from "./data";
import type { Job } from "./model";

/**
 * The jobs a list no longer has, each read by itself: null once there is no
 * such job. One that is not read yet, or could not be, is not in the answer.
 * A job is asked for again while it `stays` in the list, only further down.
 */
export function useLeft(ids: string[], stays: (job: Job) => boolean) {
  const combine = useCallback(
    (reads: UseQueryResult<Job>[]) => {
      const left: Record<string, Job | null> = {};
      reads.forEach(({ data, error }, index) => {
        if (isGone(error)) left[ids[index]] = null;
        else if (data) left[ids[index]] = data;
      });
      return left;
    },
    [ids],
  );
  return useQueries({
    queries: ids.map((id) => ({
      ...newJobReads,
      queryKey: jobKeys.one(id),
      queryFn: ({ signal }: { signal: AbortSignal }) => readJob(id, signal),
      staleTime: 0,
      refetchInterval: ({ state }: Query<Job>) =>
        isGone(state.error) || (state.data && !stays(state.data))
          ? false
          : POLL_MS,
    })),
    combine,
  });
}
