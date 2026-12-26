// What stands between chai and the job sites: a pause, a recovery, and the limits
// of each site.
import { useQuery } from "@tanstack/react-query";
import { api, call, type Schema } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { POLL_MS } from "../../query/query";

/** Whether chai is paused, and a recovery that waits for the person. */
export function useAutomation(enabled = true) {
  return useQuery({
    queryKey: ["automation", "state"],
    enabled,
    queryFn: ({ signal }) => call(api.GET("/api/v1/automation", { signal })),
    refetchInterval: POLL_MS,
  });
}

/** Go on with the data as it is now. What was turned off stays off. */
export function useCompleteRecovery() {
  return useApiMutation({
    touches: ["automation", "collection", "sources", "matching"],
    mutationFn: () => call(api.POST("/api/v1/recovery/complete")),
  });
}

/** The request gate of every job site. */
export function useProviders(enabled = true, refetchInterval?: number) {
  return useQuery({
    queryKey: ["providers", "list"],
    enabled,
    ...(refetchInterval && { refetchInterval }),
    queryFn: async ({ signal }) =>
      (await call(api.GET("/api/v1/providers", { signal }))).items,
  });
}

export function useUpdateProvider() {
  return useApiMutation({
    touches: ["providers"],
    mutationFn: ({
      id,
      ...body
    }: Omit<Schema<"ProviderUpdate">, "clear_cooldown"> & { id: string }) =>
      call(
        api.PATCH("/api/v1/providers/{provider_id}", {
          params: { path: { provider_id: id } },
          body: { clear_cooldown: false, ...body },
        }),
      ),
  });
}
