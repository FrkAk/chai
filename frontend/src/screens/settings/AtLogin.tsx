import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { api, ApiError, call } from "../../api/client";
import { useApiMutation } from "../../query/mutation";
import { invalidate } from "../../query/query";
import { useShell } from "../../shell/context";
import { Switch } from "../../ui/Choice";
import { useOffline } from "../../ui/Frame";
import { Row } from "./Row";

const queryKey = ["at-login"] as const;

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
    touches: queryKey,
    mutationFn: (on: boolean) =>
      call(
        api.PATCH("/api/v1/at-login", {
          body: { on },
          signal: AbortSignal.timeout(6000),
        }),
      ),
  });
  // Returning from a terminal need not change tab visibility.
  useEffect(() => {
    if (demo) return;
    const refresh = () => void invalidate(queryKey);
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [demo]);

  if (demo || (read.isPending && !offline)) return null;
  const choice = read.error || offline ? undefined : read.data;
  if (review && !choice && !write.error) return null;
  const error = read.error || write.error;
  const message = offline
    ? "Reconnect to check."
    : error instanceof ApiError
      ? error.message
      : read.error
        ? "Could not check. Reload the page."
        : error
          ? "No answer from Chai. Reload the page to see how it is set."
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
