import { useEffect, useState } from "react";
import { sameWorkspace } from "../api/client";
import { useLastMatching } from "../query/shell";
import { queryClient } from "../query/query";
import { useUpdates } from "../query/updates";
import { ReleaseNotes, Update, releaseWords } from "../screens/street/Update";
import { keepAgain, someUnkept } from "../ui/drafts";
import { THERE } from "../ui/computer";
import { Line } from "../ui/Frame";
import { isTyping } from "../ui/keys";
import { useSlip } from "../ui/Slip";
import { askedOf } from "./limit";
import { pageInUse } from "./Main";

/** An edit or write that must finish before the page can reload. */
function unfinished() {
  return (
    someUnkept() ||
    isTyping(document.activeElement) ||
    document.querySelector('dialog[open], [aria-invalid="true"]') ||
    queryClient.isMutating()
  );
}

/** Follow a press across pages and the restart, even if the answer briefly goes away. */
export function UpdateLine({
  street,
  applications,
}: {
  street: boolean;
  applications?: number;
}) {
  const { data, refetch, failureCount, dataUpdatedAt, errorUpdatedAt } =
    useUpdates(false);
  const { say } = useSlip();
  const [target, setTarget] = useState<string>();
  const phase = data?.installation;
  const active =
    phase === "preparing" || phase === "backup" || phase === "restarting";
  if (active && data?.available && data.available !== target)
    setTarget(data.available);
  const done = !!target && data?.running === target;
  const checks = useLastMatching();
  const [offer, setOffer] = useState<string | null>();
  const [heard, setHeard] = useState<string>();
  // A newer offer waits for the first application. The installed release does not.
  const newer = applications && data?.notice;
  const notice = newer ? data.available : data?.updated ? data.running : null;
  if (!street && offer !== undefined) {
    if (offer) setHeard(offer);
    setOffer(undefined);
  }
  if (street && applications != null && offer === undefined && data && checks) {
    // When returning to Street the previous page can still have focus until it unmounts.
    const late = document.querySelector(".street") && pageInUse();
    const plan = document.documentElement.clientWidth < 700 && askedOf(checks);
    setOffer(!late && !plan ? notice : null);
  }
  useEffect(() => {
    const version = history.state?.chaiUpdated;
    if (version && (!street || data)) {
      history.replaceState(null, "");
      if (!street || !data?.updated)
        say({ text: `Chai ${version} is running.` });
    }
  }, [say, street, data]);
  useEffect(() => {
    if (!target) return;
    let gone = false;
    /** A slow restart or an open editor can both outlast a poll. */
    async function check() {
      if (active) {
        await refetch({ cancelRefetch: false });
        return;
      }
      if (!done) {
        setTarget(undefined);
        if (!document.getElementById("update-failed"))
          say({
            text: `Could not update chai. Chai ${data?.running} is still running. Settings has more.`,
            stays: "refused",
          });
        return;
      }
      if (!(await sameWorkspace().catch(() => false)) || gone) return;
      keepAgain();
      if (unfinished()) return;
      history.replaceState({ chaiUpdated: target }, "");
      location.reload();
    }
    if (!active) void check();
    const timer = setInterval(() => void check(), 1000);
    return () => {
      gone = true;
      clearInterval(timer);
    };
  }, [target, active, done, refetch, say, data?.running]);
  const shown = data && !!notice && offer === notice && !active && !done;
  const progress = done
    ? `Chai ${target} is ready. ${!active && unfinished() ? "Finish editing to reload." : "This page will reload."}`
    : !active
      ? null
      : failureCount && errorUpdatedAt - dataUpdatedAt > 120_000
        ? `Chai has not returned. Run uv run chai status in the chai folder${THERE}.`
        : phase === "restarting"
          ? "Chai is restarting. This page will reload."
          : failureCount
            ? "Waiting for chai to answer."
            : phase === "backup"
              ? "Saving a backup before chai restarts."
              : `Getting chai ${target} ready. You can keep working.`;
  return (
    <Line
      status={shown ? releaseWords(data, notice) : progress}
      quiet={shown && offer === heard && !target}
    >
      {shown && (
        <ReleaseNotes street version={notice}>
          {newer ? <Update data={data} street /> : null}
        </ReleaseNotes>
      )}
    </Line>
  );
}
