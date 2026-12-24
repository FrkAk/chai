// What a person does with a source, and what the slip says about it.
import type { ReactNode } from "react";
import { useSlip, type SlipAction } from "../../ui/Slip";
import { failedTasks, refusal, type CheckView, type SourceView } from "./model";
import { notStarted } from "./words";
import { useStartNotice } from "./StartNotice";
import {
  useCheckNow,
  useCollectionSwitch,
  useRetryCheck,
  useSetEnabled,
  useSourcesBulk,
  useStopCheck,
  type Tell,
} from "./queries";

/** The name of a source inside a sentence. */
const named = (name?: string | null) => (
  <strong>{name || "a removed source"}</strong>
);

/** Every change this page makes, each with its slip. */
export function useSourceActions() {
  const { say } = useSlip();
  const start = useStartNotice();
  const checkNow = useCheckNow();
  const stopCheck = useStopCheck();
  const retry = useRetryCheck();
  const setEnabled = useSetEnabled();
  const tell: Tell = (text, refused) =>
    say({ text, stays: refused ? "refused" : undefined });
  const collection = useCollectionSwitch(tell);
  const bulk = useSourcesBulk(tell);

  /** What a change says when it is done, or why it was refused. */
  const says = (text: ReactNode, actions?: SlipAction[]) => ({
    onSuccess: () => say({ text, actions }),
    onError: (error: Error) => tell(refusal(error), true),
  });
  /** Pause a source or let it go on. The Undo is made against the new version. */
  function toggle(source: SourceView) {
    const enabled = !source.enabled;
    if (setEnabled.isPending || !source.automatic_collection) return;
    setEnabled.mutate(
      { source, enabled },
      {
        onSuccess: (saved) =>
          say({
            text:
              enabled && start ? (
                <>
                  Turned on {named(source.name)}. {start}
                </>
              ) : enabled ? (
                <>
                  Chai looks into {named(source.name)}{" "}
                  {notStarted(source) ? "now" : "again"}.
                </>
              ) : (
                <>Paused {named(source.name)}.</>
              ),
            actions: [
              {
                label: "Undo",
                undo: true,
                run: () =>
                  setEnabled.mutate(
                    { source: saved, enabled: !enabled },
                    says(
                      enabled ? (
                        <>{named(source.name)} is paused again.</>
                      ) : (
                        (start ?? <>{named(source.name)} goes on.</>)
                      ),
                    ),
                  ),
              },
            ],
          }),
        onError: (error) => tell(refusal(error), true),
      },
    );
  }

  return {
    collection,
    bulk,
    switching: setEnabled.isPending ? setEnabled.variables : undefined,
    checking: checkNow.isPending ? checkNow.variables.id : undefined,
    stopping: stopCheck.isPending ? stopCheck.variables : undefined,
    toggle,
    check(source: SourceView) {
      if (checkNow.isPending || !source.automatic_collection) return;
      checkNow.mutate(source, says(<>Checking {named(source.name)} now.</>));
    },
    /** Stop a check by its run; `name` is its source. */
    stop(run: string, name?: string | null) {
      if (stopCheck.isPending) return;
      stopCheck.mutate(
        run,
        says(<>Stopped checking {named(name)}. The jobs it found stay.</>),
      );
    },
    /** Ask again only for the parts of a check that did not work. */
    again(check: CheckView) {
      if (retry.isPending) return;
      retry.mutate(
        failedTasks(check),
        says(<>Checking {named(check.source_name)} again.</>),
      );
    },
  };
}
export type SourceActions = ReturnType<typeof useSourceActions>;
