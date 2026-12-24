// What the person's own AI proposed as names of their work, over the generated
// client. It is apart from what the page of the names does with it, which other
// pages do not load.
import { useQuery } from "@tanstack/react-query";
import { api, call } from "../../api/client";
import { untilRead } from "../../query/query";
import type { Proposal } from "./names";

/** How often a running one is asked whether it is done. */
const STEP_MS = 1000;

/** The last proposal, or null before the first. */
export function useProposal() {
  return useQuery<Proposal | null>({
    queryKey: ["sources", "proposal"],
    // Whether it is outdated depends on pages that know nothing of it.
    staleTime: 0,
    refetchInterval: (query) =>
      query.state.data?.state === "running" ? STEP_MS : untilRead(query),
    queryFn: ({ signal }) =>
      call(api.GET("/api/v1/sources/proposal", { signal })),
  });
}
