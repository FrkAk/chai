import { useQuery } from "@tanstack/react-query";
import { api, call, type Schema } from "../api/client";
import {
  standOf,
  statusWords,
  type StageKey,
} from "../screens/applications/words";

type JobHit = Pick<
  Schema<"JobSummary">,
  "id" | "title" | "company" | "location" | "triage"
> & { unlisted: boolean };
interface ApplicationHit {
  id: string;
  title: string;
  company: string;
  stage: StageKey;
  /** The same in words, for one that has no mark. */
  status: string;
}

/** How many of each kind the search shows; "Show all" opens the rest in their list. */
const SEARCH_LIMIT = 5;

/**
 * Jobs and applications for the search, in the server's relevance order (the same as
 * jobs_list and applications_list): the exact title first, then title,
 * company, location and state matches, then words found only in a posting.
 */
export function useSearch(q: string) {
  const enabled = q.trim().length >= 2;
  const jobs = useQuery({
    queryKey: ["jobs", "search", q],
    enabled,
    staleTime: 30_000,
    queryFn: async ({ signal }) => {
      const page = await call(
        api.GET("/api/v1/jobs", {
          params: { query: { q, limit: SEARCH_LIMIT } },
          signal,
        }),
      );
      return {
        total: page.total,
        items: page.items.map((row): JobHit => ({
          id: row.id,
          title: row.title,
          company: row.company,
          location: row.location,
          triage: row.triage,
          unlisted: row.signals.no_longer_listed,
        })),
      };
    },
  });
  const applications = useQuery({
    queryKey: ["applications", "search", q],
    enabled,
    staleTime: 30_000,
    queryFn: async ({ signal }) => {
      const page = await call(
        api.GET("/api/v1/applications", {
          params: { query: { q, limit: SEARCH_LIMIT } },
          signal,
        }),
      );
      return {
        total: page.total,
        items: page.items.map((row): ApplicationHit => ({
          id: row.id,
          title: String(row.job.title ?? "A job without a title"),
          company: String(row.job.company ?? ""),
          stage: standOf(row),
          status: statusWords(row),
        })),
      };
    },
  });
  return {
    loading: enabled && (jobs.isFetching || applications.isFetching),
    /** Whether a part could not be read: what is found is not everything. */
    failed: enabled && (jobs.isError || applications.isError),
    retry: () => {
      if (jobs.isError) void jobs.refetch();
      if (applications.isError) void applications.refetch();
    },
    jobs: enabled ? (jobs.data?.items ?? []) : [],
    applications: enabled ? (applications.data?.items ?? []) : [],
    totals: {
      jobs: enabled ? (jobs.data?.total ?? 0) : 0,
      applications: enabled ? (applications.data?.total ?? 0) : 0,
    },
  };
}
