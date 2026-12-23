// Writes. A mutation names the resources it changes; afterwards they are read
// again. A form that writes a record with `expected_version` keeps its own
// draft when it meets a newer version (`isConflict`), and says so.
import {
  useMutation,
  type QueryKey,
  type UseMutationOptions,
} from "@tanstack/react-query";
import { ApiError } from "../api/client";
import { attemptOf, forgetKey } from "../ui/drafts";
import { invalidate, type Resource } from "./query";

type Options<Data, Vars> = Omit<
  UseMutationOptions<Data, Error, Vars>,
  "mutationFn"
> & {
  mutationFn: (vars: Vars) => Promise<Data>;
  /** The resources this write changes; their queries are read again. */
  touches: readonly Resource[];
  /** The reads of the record a delete removes: never read again. */
  drops?: (vars: Vars) => readonly QueryKey[];
};

/** A write through the generated client that refreshes what it changed. */
export function useApiMutation<Data, Vars = void>({
  touches,
  drops,
  onSettled,
  ...options
}: Options<Data, Vars>) {
  return useMutation<Data, Error, Vars>({
    ...options,
    onSettled: async (...args) => {
      const [, error, vars] = args;
      // The workspace context (the setup checklist) sums up every resource.
      await invalidate(
        [...new Set<Resource>([...touches, "workspace"])],
        !error && drops ? drops(vars) : [],
      );
      await onSettled?.(...args);
    },
  });
}

/** Whether a failure is a version conflict: the record changed elsewhere. */
export const isConflict = (error: unknown): error is ApiError =>
  error instanceof ApiError && error.status === 409;

/**
 * Make a record from a draft, with the key of the draft: sent again after a
 * lost answer it is the same record. With other words since then the service
 * refuses the key, which tells that the first ones are kept. `choice` is what
 * the form decides by itself: a second try sends the one of the first.
 */
export async function once<Data, Choice>(
  draft: string,
  make: (idempotency_key: string, choice: Choice) => Promise<Data>,
  choice?: Choice,
) {
  try {
    const attempt = attemptOf(draft, choice as Choice);
    return await make(attempt.key, attempt.choice);
  } catch (error) {
    if (!isConflict(error) || error.code !== "conflict") throw error;
    forgetKey(draft);
    throw new ApiError(
      {
        code: "sent_before",
        message:
          "What you sent before is kept already. Send this one again if you want it too.",
      },
      409,
    );
  }
}
