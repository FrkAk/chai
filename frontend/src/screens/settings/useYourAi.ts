// What the settings know of the AI on this computer, and its one way to change
// the checks.
import { useEffect, useState, type MouseEvent } from "react";
import type { Schema } from "../../api/client";
import { useAi, useCheckAi } from "../../query/ai";
import { isConflict } from "../../query/mutation";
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
    refresh: look.mutate,
    refreshed: look.isSuccess,
    /** The sign-in is read now, so nothing can be allowed yet. */
    reading: programs.isFetching || look.isPending || (changed && !looked),
    /** The last read failed: first it has to be looked at again. */
    unsure: programs.isError || stale,
    looking: look.isPending,
    /** Look for both programs again and say who is signed in. */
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
  return {
    saveChoice: update.mutateAsync,
    saving: update.isPending ? update.variables : undefined,
    /** What was asked is not how it stands any more. */
    refused: isConflict(update.error) ? update.error : null,
    save(change: Change, done?: () => void) {
      if (update.isPending) return;
      update.mutate(
        { ...change, expected_version: data.version },
        {
          onSuccess: () => {
            if (change.allowed === false)
              say({
                text: "Permission for job checks is taken back. Company searches are separate.",
              });
            if (change.allowed !== undefined) forgetFirstAi();
            onSaved(change);
            done?.();
          },
          onError: (error) => {
            if (isConflict(error) && error.code === "choice_changed") return;
            say({
              text: !isConflict(error)
                ? "Chai did not answer. Look how it stands before you press again."
                : change.recheck ||
                    (change.start && error.code !== "person_changed")
                  ? error.message
                  : change.enabled === false && change.allowed === undefined
                    ? "This changed in another window, so checking was not turned off. If it is still on, press Turn off again."
                    : "This changed in another window, so nothing was saved. Look at it and try again.",
              stays: "refused",
            });
          },
        },
      );
    },
  };
}
export type Saving = ReturnType<typeof useSave>;
