// The reviewed sources: the list of this version, and what is chosen of it.
import { useQuery } from "@tanstack/react-query";
import { api, call, type Schema } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { POLL_MS } from "../../query/query";
import { isOffline } from "../../ui/Frame";
import { inFlight, TOUCHES, useInFlight } from "./queries";

/** The job sources this release reviewed, fixed until chai is updated. */
export function useDirectory() {
  return useQuery({
    queryKey: ["sources", "directory"],
    staleTime: Infinity,
    queryFn: ({ signal }) =>
      call(api.GET("/api/v1/sources/directory", { signal })),
  });
}

/** The saved choice of reviewed job sources and what is confirmed of it. */
export function useSelection() {
  return useQuery({
    queryKey: ["sources", "selection"],
    queryFn: ({ signal }) =>
      call(api.GET("/api/v1/sources/directory/selection", { signal })),
    refetchInterval: POLL_MS,
  });
}

const confirming = { mutationKey: ["sources", "confirm"] };

/** Confirm one review, once: never queued offline and never sent again. */
export function useConfirmSelection(
  onAnswer: (result: Schema<"ConfirmedSelection"> | Error) => void,
) {
  const pending = useInFlight(confirming);
  const mutation = useApiMutation({
    ...confirming,
    onSuccess: onAnswer,
    onError: onAnswer,
    touches: [...TOUCHES, "automation", "providers"],
    networkMode: "always",
    mutationFn: (body: Schema<"SelectionConfirm">) =>
      call(
        api.POST("/api/v1/sources/directory/confirm", {
          body,
          signal: AbortSignal.timeout(30_000),
        }),
      ),
  });
  return {
    pending,
    run(body: Schema<"SelectionConfirm">) {
      if (!isOffline() && !inFlight(confirming)) mutation.mutate(body);
    },
  };
}
