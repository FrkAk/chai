// The frame has queries here and in search.ts for the counts, the AI,
// the search, and Add a job.
import { useState, useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, call, type Schema } from "../api/client";
import { isJudged } from "../screens/jobs/summary";
import { allowedOnce, asksForOne, needsYou, type Checks } from "../shell/needs";
import { useOffline } from "../ui/Frame";
import { once, useApiMutation } from "./mutation";
import { POLL_MS, queryClient } from "./query";

export const shellKeys = {
  newJobs: ["jobs", "count", { triage: "new" }] as const,
  readyApplications: ["applications", "count", { stage: "ready" }] as const,
  profile: ["career", "profile"] as const,
  resolve: (url: string) => ["jobs", "resolve", url] as const,
  matching: ["matching", "settings"] as const,
};

/** Follow the header's answer without starting another read or timer. */
export const useLastMatching = () =>
  useSyncExternalStore(queryClient.getQueryCache().subscribe, () =>
    queryClient.getQueryData<Checks>(shellKeys.matching),
  );

/**
 * The current permission and progress, polled only while visible, and more
 * often in the states that pass `soon`.
 */
export function useMatching<Data = Checks>(
  select?: (checks: Checks) => Data,
  soon: Checks["state"][] = ["starting"],
) {
  return useQuery({
    queryKey: shellKeys.matching,
    // One that hangs has failed after a while: what it would say is of now.
    queryFn: ({ signal }) =>
      call(
        api.GET("/api/v1/matching", {
          signal: AbortSignal.any([signal, AbortSignal.timeout(POLL_MS / 2)]),
        }),
      ),
    refetchInterval: ({ state: { data } }) =>
      data &&
      (soon.includes(data.state) || allowedOnce(data) || asksForOne(data))
        ? 5_000
        : POLL_MS,
    // Whoever comes back online waits for this one (`useChecks`).
    refetchOnReconnect: "always",
    select,
  });
}

/**
 * The last answer of `useMatching`, and as `checks` only while it is about now:
 * not after a read that failed, nor without a network and until the first read
 * afterwards.
 */
export function useChecks() {
  const { data, dataUpdatedAt, isError } = useMatching();
  const offline = useOffline();
  const [old, setOld] = useState(0);
  if (offline && old !== dataUpdatedAt) setOld(dataUpdatedAt);
  const isNow = !isError && !offline && dataUpdatedAt !== old;
  return {
    data,
    dataUpdatedAt,
    checks: isNow ? data : undefined,
    failed: isError && !offline,
  };
}

/** As often as the service asks the program itself, at most. */
const PLAN_MS = 15 * 60_000;

/**
 * How much of the plan of a program is used, read again for another account but
 * not for another page. It is no part of `matching`: the program can take 10
 * seconds to answer, and a write waits for the reads it touches.
 */
export function usePlan(
  program: Schema<"AiRun">["program"] | null,
  account?: string | null,
) {
  return useQuery({
    enabled: !!program,
    queryKey: ["ai", "plan", program, account],
    staleTime: PLAN_MS,
    refetchInterval: PLAN_MS,
    queryFn: ({ signal }) =>
      call(
        api.GET("/api/v1/ai/plan", {
          params: { query: { program: program! } },
          signal,
        }),
      ),
  });
}

/**
 * After a press that gives the AI something. It begins once chai has looked at
 * its sign-in, which can take some seconds.
 */
export function aiAsked() {
  const read = () =>
    void queryClient.invalidateQueries({ queryKey: shellKeys.matching });
  read();
  for (const later of [3_000, 8_000, 15_000]) setTimeout(read, later);
}

/** Whether More has something to do. A run that is on comes before it there. */
const waitsInMore = (checks: Checks) =>
  !allowedOnce(checks) && needsYou(checks);

/**
 * What waits in three places: new jobs worth a look (all new ones as long as
 * none has a verdict), applications ready to send, and an AI that needs the
 * person.
 */
export function useWaiting() {
  const jobs = useQuery({
    queryKey: shellKeys.newJobs,
    queryFn: ({ signal }) =>
      call(
        api.GET("/api/v1/jobs", {
          params: { query: { triage: "new", include_counts: true, limit: 1 } },
          signal,
        }),
      ),
    refetchInterval: POLL_MS,
  });
  const applications = useQuery({
    queryKey: shellKeys.readyApplications,
    queryFn: ({ signal }) =>
      call(
        api.GET("/api/v1/applications", {
          params: { query: { limit: 1 } },
          signal,
        }),
      ),
    refetchInterval: POLL_MS,
  });
  const ai = useMatching(waitsInMore);
  const counts = jobs.data?.counts;
  return {
    jobs:
      counts && isJudged(counts.verdicts)
        ? counts.verdicts.relevant
        : counts?.new,
    applications: applications.data?.total,
    desk: applications.data?.stage_counts?.ready,
    more: Number(ai.isSuccess && ai.data),
  };
}

/** A job already in the workspace at this address, if any. */
export function useKnownJob(url: string) {
  const valid = /^https?:\/\/\S+\.\S+/.test(url);
  const query = useQuery({
    queryKey: shellKeys.resolve(url),
    enabled: valid,
    queryFn: ({ signal }) =>
      call(
        api.GET("/api/v1/jobs/resolve", {
          params: { query: { url } },
          signal,
        }),
      ),
  });
  return valid ? (query.data?.items?.[0] ?? null) : null;
}

type NewJob = Pick<
  Schema<"JobInput">,
  "url" | "posting" | "title" | "company" | "location"
> & {
  /** The draft it comes from. */
  draft: string;
};

/** Add a job by its address or its pasted text. */
export function useAddJob() {
  return useApiMutation({
    touches: ["jobs", "stats", "matching"],
    // chai knows an ad by its address, and one without by the key of its draft.
    mutationFn: ({ draft, ...job }: NewJob) => {
      const send = (idempotency_key?: string) =>
        call(
          api.POST("/api/v1/jobs", {
            body: { ...job, idempotency_key } as Schema<"JobInput">,
          }),
        );
      return job.url ? send() : once(draft, send);
    },
  });
}
