import { useRef } from "react";
import { onDevice } from "../../api/client";
import { useMatching } from "../../query/shell";
import { onceGone } from "../../shell/Main";
import { href } from "../../shell/router";
import { firstAi } from "../ai/firstAi";
import { PROGRAMS, PROVIDERS } from "../ai/programs";
import { goesOnAlone, standing } from "../settings/ai";
import { AllowChecks } from "../settings/Background";
import { useAutomation } from "../settings/gate";
import { useChoice, useSave, type Checks } from "../settings/useYourAi";

/** What the AI does from now on, and the question whether it may. */
function Stands({ data, stale }: { data: Checks; stale: boolean }) {
  const place = useRef<HTMLDivElement>(null);
  /** What was pressed is gone: reading goes on at how it stands. */
  const toPlace = (pressed: Element | null) =>
    onceGone(pressed, () => place.current?.focus());
  const picked = data.harness ?? firstAi()?.provider;
  const ai = useChoice(
    data,
    stale,
    ({ currentTarget }) => toPlace(currentTarget),
    picked ?? undefined,
  );
  const saving = useSave(data, () => toPlace(document.activeElement));
  const { data: automation } = useAutomation();
  const id = PROVIDERS.find((one) => one === picked);
  /** The place where the checks are turned on, put right and turned off. */
  const settings = (words: string) => (
    <a
      className="ch-link"
      href={href("settings", {}, { section: "preparation" })}
    >
      {words}
    </a>
  );
  if (!id)
    return (
      <div>
        <strong>Without an AI</strong> you sort new jobs yourself.
        {!onDevice && <> You can add one any time in {settings("Settings")}.</>}
      </div>
    );
  const { name } = PROGRAMS[id];
  const asks =
    !data.enabled || ["not_allowed", "account_changed"].includes(data.state);
  const allows =
    asks &&
    !onDevice &&
    ai.ready &&
    !ai.elsewhere &&
    !automation?.paused &&
    !automation?.recovery;
  return (
    <>
      <div ref={place} tabIndex={-1}>
        <strong>{name}</strong>{" "}
        {asks ? (
          <>
            checks no new jobs yet.
            {!allows && !onDevice && (
              <> You can turn that on any time in {settings("Settings")}.</>
            )}
          </>
        ) : goesOnAlone(data) ? (
          "reads new ads and says why each one fits or not. You decide."
        ) : (
          <>
            checks no ads yet. {standing(data).lead}.{" "}
            {!onDevice && settings("Put it right")}
          </>
        )}
      </div>
      {allows && <AllowChecks id={id} ai={ai} data={data} saving={saving} />}
    </>
  );
}

/** What the AI does from now on, or that the person sorts new jobs alone. */
export default function AiStands() {
  const { data, isError } = useMatching();
  if (!data || data.state === "providers_closed") return null;
  return <Stands data={data} stale={isError} />;
}
