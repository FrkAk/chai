// What the settings know of the AI on this computer, and its one way to change
// the checks.
import { useEffect, useState, type MouseEvent } from "react";
import type { Schema } from "../../api/client";
import { asksForHarness, useAi, useCheckAi } from "../../query/ai";
import { isConflict } from "../../query/mutation";
import { queryClient } from "../../query/query";
import { shellKeys } from "../../query/shell";
import { useSlip } from "../../ui/Slip";
import { forgetFirstAi } from "../ai/firstAi";
import { chooseAi, type Provider } from "../ai/programs";
import { permissionFor, signedInSummary } from "./ai";
import { useUpdateMatching } from "./queries";

export type Checks = Schema<"Matching">;
type Change = Omit<Schema<"MatchingUpdate">, "expected_version">;

/** A background read cannot replace a sign-in beside an unpressed permission. */
export function useShownLogin(
  provider: Provider | null | undefined,
  program: Schema<"AIProgram"> | undefined,
) {
  const [shown, show] = useState<string>();
  const current =
    provider && program?.state === "signed_in"
      ? JSON.stringify([provider, program.account, program.login_version])
      : undefined;
  if (!shown && current) show(current);
  return {
    moved: !!shown && !!current && shown !== current,
    reset: () => show(undefined),
  };
}

/** Which AI is meant, and whether what is known of it is fresh. */
export function useChoice(
  data: Checks,
  stale: boolean,
  onLook: (event: MouseEvent) => void,
  /** What was picked before. */
  before?: Provider | "none",
) {
  const { say } = useSlip();
  const programs = useAi(true);
  const look = useCheckAi();
  const [picked, pick] = useState(before);
  // Another account signed in: who it is now is read again before it is asked.
  const changed = data.state === "account_changed";
  const [looked, setLooked] = useState(false);
  const { mutate } = look;
  useEffect(() => {
    if (!changed) return;
    mutate(false, { onSettled: () => setLooked(true) });
    return () => setLooked(false);
  }, [changed, mutate]);
  const none = picked === "none";
  const ai = chooseAi(programs.data, (none ? null : picked) ?? data.harness);
  const chosen = none ? null : ai.chosen;
  const { account, same } = permissionFor(data, chosen, programs.data);
  return {
    ...ai,
    chosen,
    none,
    ready: ai.ready && !none,
    account,
    loginVersion: chosen ? programs.data?.[chosen].login_version : undefined,
    same,
    pick,
    programs,
    check: look,
    refresh: look.mutate,
    refreshed: look.isSuccess,
    /** The sign-in is read now, so nothing can be allowed yet. */
    reading: programs.isFetching || look.isPending || (changed && !looked),
    /** The last read failed: first it has to be looked at again. */
    unsure: programs.isError || stale,
    looking: look.isPending,
    /** Look for the harnesses again and say who is signed in. */
    look(event: MouseEvent) {
      if (look.isPending) return;
      onLook(event);
      mutate(data.state === "pending_login", {
        onSuccess(found) {
          say({ text: signedInSummary(found) });
        },
        onError: () =>
          say({
            text: "Chai did not answer. Look again in a moment.",
            stays: "refused",
          }),
      });
    },
  };
}
export type Chosen = ReturnType<typeof useChoice>;

/** One change of the checks at a time, and what became of it in a slip. */
export function useSave(data: Checks, onSaved: (change: Change) => void) {
  const { say } = useSlip();
  const update = useUpdateMatching();
  /** Say why nothing was saved. */
  function refuse(error: Error, change: Change) {
    say({
      text: !isConflict(error)
        ? "Chai did not answer. Look how it stands before you press again."
        : error.code !== "conflict" || change.recheck
          ? error.message
          : change.enabled === false
            ? "This changed in another window, so checking was not turned off. If it is still on, press it again."
            : "This changed in another window, so nothing was saved. Look at it and try again.",
      stays: "refused",
    });
  }
  return {
    saveChoice: update.mutateAsync,
    saving: update.isPending ? update.variables : undefined,
    /** Turn checks on, or hand on that the harness has no yes for this account. */
    async turnOn(chosen: Change) {
      const change = { ...chosen, enabled: true };
      try {
        // The yes before it may have changed the version already.
        const now = queryClient.getQueryData<Checks>(shellKeys.matching);
        await update.mutateAsync(
          { ...change, expected_version: (now ?? data).version },
          {
            onSuccess() {
              forgetFirstAi();
              onSaved(change);
            },
          },
        );
      } catch (error) {
        if (!asksForHarness(error)) refuse(error as Error, change);
        throw error;
      }
    },
    save(change: Change, done?: () => void, refused?: () => void) {
      if (update.isPending) return;
      update.mutate(
        { ...change, expected_version: data.version },
        {
          onSuccess: () => {
            onSaved(change);
            done?.();
          },
          onError: (error) => {
            refuse(error, change);
            refused?.();
          },
        },
      );
    },
  };
}
export type Saving = ReturnType<typeof useSave>;
