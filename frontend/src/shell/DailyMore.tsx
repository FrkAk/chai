import { useIsMutating } from "@tanstack/react-query";
import type { MouseEvent } from "react";
import { api, ApiError, call } from "../api/client";
import { useApiMutation } from "../query/mutation";
import { POLL_MS } from "../query/query";
import { Button, TextButton } from "../ui/Button";
import { useSlip } from "../ui/Slip";
import { onceGone } from "./Main";

const mutationKey = ["matching", "daily-more"];

/** Answer the same daily stop from the header or Settings. */
export function DailyMore({
  version,
  className,
  main,
  onLost,
  onPress,
}: {
  version: string;
  className?: string;
  main?: boolean;
  onLost?: () => void;
  onPress?: (event: MouseEvent) => void;
}) {
  const { say } = useSlip();
  const sending = useIsMutating({ mutationKey });
  const answer = useApiMutation({
    mutationKey,
    networkMode: "always",
    touches: ["matching"],
    mutationFn: () =>
      call(
        api.POST("/api/v1/matching/daily-more", {
          signal: AbortSignal.timeout(POLL_MS / 2),
          body: { expected_version: version },
        }),
      ),
    onError: (error) =>
      say({
        text:
          error instanceof ApiError
            ? error.message
            : "Chai did not answer. Look again in a moment.",
        stays: "refused",
      }),
  });
  const Action = main ? Button : TextButton;
  return (
    <Action
      {...(main ? { main } : {})}
      className={className}
      busy={answer.isPending && "Saving"}
      disabled={!!sending && !answer.isPending}
      onFocus={({ currentTarget }) => {
        if (onLost) onceGone(currentTarget, onLost);
      }}
      onClick={(event) => {
        if (onLost) onceGone(event.currentTarget, onLost);
        onPress?.(event);
        answer.mutate();
      }}
    >
      Go on
    </Action>
  );
}
