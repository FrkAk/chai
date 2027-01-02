import { useState, type ReactNode } from "react";
import { onDevice } from "../api/client";
import { useWorkspaceInfo } from "../query/workspace";
import { DEMO_DURATION } from "../ui/computer";
import { TextButton } from "../ui/Button";
import { Line, OfflineLine, useOffline } from "../ui/Frame";
import { addressNotice } from "./address";
import { href, useRoute } from "./router";
import { PlanLine } from "./PlanLine";

/** A line that can be put away. It stays away as long as `store` keeps it. */
function HiddenLine({
  store,
  name,
  value,
  children,
}: {
  store: () => Storage;
  name: string;
  value: string;
  children: ReactNode;
}) {
  const [hidden, setHidden] = useState(() => {
    try {
      return store().getItem(name) === value;
    } catch {
      return false;
    }
  });
  if (hidden) return null;
  return (
    <Line>
      <span>{children}</span>
      <TextButton
        onClick={() => {
          try {
            store().setItem(name, value);
          } catch {
            // Storage can be refused: it is away until the next load.
          }
          setHidden(true);
        }}
      >
        Hide
      </TextButton>
    </Line>
  );
}

/** What holds on every page: no network, much of the AI plan used, invented data, another address. */
export function Lines({ demo }: { demo: boolean }) {
  const { query, id, def } = useRoute();
  const part =
    id === "setup"
      ? query.get("step") === "ai"
        ? "ai"
        : "sources"
      : id === "settings"
        ? "ai"
        : (def.parent ?? id);
  const offline = useOffline();
  const info = useWorkspaceInfo();
  const notice = addressNotice(info.data?.origin, location.origin);
  return (
    <>
      {offline && <OfflineLine />}
      <PlanLine />
      {query.get("from") === "review" && (
        <Line>
          <a
            className="ch-link"
            href={href("setup", {}, { step: "done", part })}
          >
            Back to the start page
          </a>
        </Line>
      )}
      {demo && (
        <HiddenLine
          store={() => sessionStorage}
          name="chai-demo-banner"
          value="dismissed"
        >
          <strong>This is a demo.</strong> People, companies and jobs are
          invented. {DEMO_DURATION}
        </HiddenLine>
      )}
      {notice && !onDevice && (
        <HiddenLine
          key={notice.fix}
          store={() => localStorage}
          name="chai.address-notice"
          value={notice.fix}
        >
          <strong>Agents and scripts still use {notice.used}.</strong> To use
          this address for them too, set <code>{notice.fix}</code> and start
          chai again.
        </HiddenLine>
      )}
    </>
  );
}
