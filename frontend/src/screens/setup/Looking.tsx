import type { ReactNode } from "react";
import { useLastMatching } from "../../query/shell";
import { href } from "../../shell/router";
import { commonInterval, completeSources } from "../sources/model";
import { inRecovery } from "../sources/waiting";
import { overview, scheduleWords } from "../sources/words";
import { useGate, useSources } from "../sources/queries";

/** How chai looks on its own now, or `children` as long as it has no source. */
export function Looking({ children }: { children: ReactNode }) {
  const { data } = useSources();
  const gate = useGate(true);
  const start = useLastMatching()?.before_start;
  if (!data) return null;
  const list = data.items;
  if (!list.length) return children;
  const running = list.filter(({ enabled }) => enabled);
  const often = commonInterval(running)
    ? ` ${scheduleWords(running[0])}`
    : ", each at its own time";
  if (gate.pending) return null;
  const held = inRecovery(gate)
    ? "Chai waits until you have looked at your data."
    : gate.automation?.paused || gate.collection?.enabled === false
      ? "It looks nowhere now, because looking is paused."
      : !running.length
        ? "It looks nowhere on its own until you turn one on."
        : gate.unread
          ? "Chai could not see when it looks again."
          : "";
  return (
    <p role="status">
      <strong>
        {completeSources(list, data.total)
          ? overview(list, gate)
          : `You have ${data.total} sources.`}
      </strong>{" "}
      {held ? (
        <>
          {held}{" "}
          <a className="ch-link" href={href("sources")}>
            See the sources
          </a>
        </>
      ) : start ? (
        `Once you start, chai looks${often}.`
      ) : (
        `Chai looks on its own${often}.`
      )}
    </p>
  );
}
