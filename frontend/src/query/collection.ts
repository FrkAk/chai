import { useQuery } from "@tanstack/react-query";
import { api, call } from "../api/client";
import { POLL_MS } from "./query";

/** Source failures and the schedule of automatic checks, for Jobs and Where jobs come from. */
export function useCollection() {
  return useQuery({
    queryKey: ["collection", "state"],
    queryFn: ({ signal }) => call(api.GET("/api/v1/collection", { signal })),
    refetchInterval: POLL_MS,
  });
}
