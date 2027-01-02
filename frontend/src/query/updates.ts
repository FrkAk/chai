import { useQuery } from "@tanstack/react-query";
import { api, call, onDevice, type Schema } from "../api/client";
import { useApiMutation } from "./mutation";
import { POLL_MS, queryClient } from "./query";

const queryKey = ["updates"];

/** Read the service's last answer without asking GitHub again. */
export function useUpdates(enabled = true) {
  return useQuery({
    queryKey,
    enabled: enabled && !onDevice,
    queryFn: ({ signal }) =>
      call(
        api.GET("/api/v1/updates", {
          signal: AbortSignal.any([signal, AbortSignal.timeout(6000)]),
        }),
      ),
    refetchInterval: enabled ? POLL_MS : false,
  });
}

/** Keep the confirmed answer even if an earlier read is still in flight. */
async function confirmed(data: Schema<"UpdateStatus">) {
  await queryClient.cancelQueries({ queryKey });
  queryClient.setQueryData(queryKey, data);
}

/** Look once or change the daily switch. */
export function useCheckUpdates() {
  return useApiMutation({
    touches: [],
    onSuccess: confirmed,
    onError: () => void queryClient.invalidateQueries({ queryKey }),
    mutationFn: (choice: Schema<"UpdateChoice"> | "look") =>
      choice === "look"
        ? call(api.POST("/api/v1/updates/look"))
        : call(api.PATCH("/api/v1/updates", { body: choice })),
  });
}

/** Hide or install only the version the person saw. */
export function useUpdateVersion(action: "dismiss" | "now") {
  return useApiMutation({
    touches: [],
    onSuccess: confirmed,
    onError: () => void queryClient.invalidateQueries({ queryKey }),
    mutationFn: (version: string) =>
      call(
        api.POST(`/api/v1/updates/${action}`, {
          body: { version },
          signal: AbortSignal.timeout(12000),
        }),
      ),
  });
}
