// The buttons that answer a question about a limit of the AI plan, in the line
// under the header and in the sheet of the teapot.
import { useMutation } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";
import { api, ApiError, call, onDevice, type Schema } from "../api/client";
import { isConflict } from "../query/mutation";
import { invalidate, POLL_MS, queryClient } from "../query/query";
import { shellKeys } from "../query/shell";
import { Button, TextButton } from "../ui/Button";
import { AT_COMPUTER } from "../ui/computer";
import { useSlip } from "../ui/Slip";
import { answersTo, limitName, outcome, type LimitKind } from "./limit";
import { onceGone } from "./Main";
import type { Checks } from "./needs";

/** What a person says about a limit as `checks` had it then. */
type Said = Pick<Schema<"LimitAnswerInput">, "limit" | "answer"> & {
  checks: Checks;
};
const sent = { mutationKey: ["matching", "answer"] };
const mutations = queryClient.getMutationCache();

/** The answer that is on its way, wherever it was given. Only one is at a time. */
const useSending = () =>
  useSyncExternalStore(
    mutations.subscribe,
    () =>
      mutations.find({ ...sent, status: "pending" })?.state.variables as
        Said | undefined,
  );

/**
 * Let the checks go on past a limit, or stop them until it starts again. The
 * answer is about the limit as `checks` has it: one that has changed since is
 * refused. Then chai says what the checks say, which can be the answer of
 * another window, and `onDone` follows once the question is settled.
 */
function useAnswer(onDone?: () => void) {
  const { say } = useSlip();
  return useMutation({
    ...sent,
    // One that hangs has failed after a while, also offline.
    networkMode: "always",
    mutationFn: ({ checks, limit, answer }: Said) => {
      const { step, until, version } = checks.plan![limit]!;
      return call(
        api.PATCH("/api/v1/matching", {
          signal: AbortSignal.timeout(POLL_MS / 2),
          body: {
            limit: {
              program: checks.harness!,
              limit,
              until: until!,
              step: step!,
              expected_version: version,
              answer,
            },
          },
        }),
      );
    },
    onSettled: async (_, error, { checks, limit }) => {
      await invalidate(["matching"]);
      const { data, isInvalidated } = queryClient.getQueryState<Checks>(
        shellKeys.matching,
      )!;
      const version = (from?: Checks) => from?.plan?.[limit]?.version;
      const isSettled = version(data) !== version(checks);
      if (isInvalidated)
        say({
          text: "Chai did not answer, so it is not known what holds now. Look again in a moment.",
          stays: "refused",
        });
      else if (error && !isSettled && !isConflict(error))
        say({
          text:
            error instanceof ApiError
              ? error.message
              : "Chai did not answer. Try again.",
          stays: "refused",
        });
      else {
        const text = outcome(data!);
        if (text) say({ text });
        onDone?.();
      }
    },
  });
}

/**
 * The buttons for one limit. They belong to this question: another one gets
 * buttons of its own, so a press that began before does nothing.
 */
export default function Answers({
  checks,
  limit,
  onDone,
  onLost,
  onlyGoOn,
}: {
  checks: Checks;
  limit: LimitKind;
  onDone?: () => void;
  /** The status box offers Go on as its only plan answer. */
  onlyGoOn?: boolean;
  /** The buttons are gone and the focus with them. */
  onLost: () => void;
}) {
  const { mutate } = useAnswer(onDone);
  const sending = useSending();
  const { account, harness, plan } = checks;
  const { holds, step, version } = plan![limit]!;
  if (onDevice) return <p>{AT_COMPUTER}</p>;
  const choices = answersTo(plan![limit]!);
  return (
    onlyGoOn ? choices.filter(([answer]) => answer === "go_on") : choices
  ).map(([answer, label]) => {
    const isSending = sending?.limit === limit && sending.answer === answer;
    const main = onlyGoOn && holds;
    const Action = main ? Button : TextButton;
    return (
      <Action
        {...(main ? { main } : {})}
        key={JSON.stringify([
          harness,
          account,
          limit,
          step,
          holds,
          version,
          answer,
        ])}
        aria-label={
          isSending ? undefined : `${label}, ${limitName(checks, limit)}`
        }
        busy={isSending && "Saving"}
        disabled={!!sending && !isSending}
        onFocus={({ currentTarget }) => onceGone(currentTarget, onLost)}
        onClick={({ currentTarget }) => {
          onceGone(currentTarget, onLost);
          mutate({ checks, limit, answer });
        }}
      >
        {label}
      </Action>
    );
  });
}
