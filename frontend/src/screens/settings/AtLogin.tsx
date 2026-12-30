import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { api, ApiError, call } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { queryClient } from "../../query/query";
import { useShell } from "../../shell/context";
import { Switch } from "../../ui/Choice";
import { useOffline } from "../../ui/Frame";
import { Row } from "./Row";

const queryKey = ["at-login"];

/** This computer's login item changes only when the person presses the switch. */
export function AtLogin({ review = false }: { review?: boolean }) {
  const { demo } = useShell();
  const offline = useOffline();
  const read = useQuery({
    queryKey,
    enabled: !demo,
    staleTime: 0,
    gcTime: 0,
    refetchInterval: false,
    retry: false,
    queryFn: ({ signal }) =>
      call(
        api.GET("/api/v1/at-login", {
          signal: AbortSignal.any([signal, AbortSignal.timeout(6000)]),
        }),
      ),
  });
  const write = useApiMutation({
    touches: [],
    mutationFn: (on: boolean) =>
      call(
        api.PATCH("/api/v1/at-login", {
          body: { on },
          signal: AbortSignal.timeout(6000),
        }),
      ),
    async onSuccess(data) {
      await queryClient.cancelQueries({ queryKey });
      queryClient.setQueryData(queryKey, data);
    },
    onError: () => queryClient.invalidateQueries({ queryKey }),
  });
  // Returning from a terminal need not change tab visibility.
  const { refetch } = read;
  useEffect(() => {
    if (demo) return;
    const refresh = () => void refetch({ cancelRefetch: false });
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [demo, refetch]);

  if (demo || (read.isPending && !offline)) return null;
  const choice = read.error || offline ? undefined : read.data;
  if (review && !choice && !write.error) return null;
  // A lost save response can be followed by a read confirming the change.
  const error = read.error || (choice?.on !== write.variables && write.error);
  const message = offline
    ? "Reconnect to check."
    : error instanceof ApiError && error.code === "at_login"
      ? error.message
      : read.error
        ? "Could not check. Reload the page."
        : error
          ? "Could not save. Try again."
          : null;
  return (
    <Row
      title={<span id="at-login">Start chai at login{review && "?"}</span>}
      control={
        choice && (
          <Switch
            labelledBy="at-login"
            on={choice.on}
            busy={write.isPending}
            onChange={(on) => write.mutate(on)}
          />
        )
      }
    >
      <span role="status">
        {message ||
          choice?.message ||
          "Chai works in the background. No browser opens."}
      </span>
    </Row>
  );
}
