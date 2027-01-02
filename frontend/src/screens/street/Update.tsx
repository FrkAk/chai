import { ApiError, type Schema } from "../../api/client";
import { useUpdateVersion } from "../../query/updates";
import { focusPage, onceGone } from "../../shell/Main";
import { Button, TextButton } from "../../ui/Button";
import { THERE } from "../../ui/computer";
import { keepAgain, someUnkept } from "../../ui/drafts";
import { useOffline } from "../../ui/Frame";
import { SiteLink } from "../../ui/SiteLink";
import { useSlip } from "../../ui/Slip";
import { REPOSITORY } from "../settings/shared";

type Release = Schema<"UpdateStatus">;

/** Opening the installed release or pressing Not now retires the Street notice. */
export function ReleaseNotes({
  version,
  street,
  children,
}: {
  version: string;
  street?: boolean;
  children?: React.ReactNode;
}) {
  const hide = useUpdateVersion("dismiss");
  const offline = useOffline();
  const { say } = useSlip();
  /** Restore focus when the line disappears. Settings keeps its link. */
  function dismiss(event: React.MouseEvent) {
    if (event.button > 1) return;
    if (street) onceGone(event.currentTarget, focusPage);
    hide.mutate(version, {
      onError: () =>
        say({
          text: "Could not hide this notice. Try again.",
          stays: "refused",
        }),
    });
  }
  return (
    <>
      {children ?? (
        <SiteLink
          url={`${REPOSITORY}/releases/tag/v${version}`}
          onClick={dismiss}
          onAuxClick={dismiss}
        >
          What's new
        </SiteLink>
      )}
      {street && (
        <TextButton
          disabled={offline}
          busy={hide.isPending && "Hiding"}
          onClick={dismiss}
        >
          Not now
        </TextButton>
      )}
    </>
  );
}

/** The same release and recovery instructions on Street and in Settings. */
export function releaseWords(data: Release, streetVersion?: string) {
  if (streetVersion === data.running)
    return <strong>Chai is now {data.running}.</strong>;
  return data.installation === "failed" ? (
    <>
      <strong id="update-failed">Could not update to {data.available}.</strong>{" "}
      Chai {data.running} is still running. To try again and see why, run{" "}
      <code>uv run chai update</code> in the chai folder{THERE}.
    </>
  ) : (
    <>
      <strong>Chai {data.available} is available.</strong>
      {streetVersion &&
        data.installation === "ready" &&
        " The update saves a backup and restarts chai."}
    </>
  );
}

/** The actions for an available release, with text buttons on Street. */
export function Update({ data, street }: { data: Release; street?: boolean }) {
  const install = useUpdateVersion("now");
  const { say } = useSlip();
  const phase = data.installation;
  /** A refusal stays until the person puts it away. */
  const refuse = (text: string) => say({ text, stays: "refused" });
  const Press = street ? TextButton : Button;
  /** Retry browser storage before letting a restart interrupt a draft. */
  function start() {
    keepAgain();
    if (someUnkept()) return refuse("Save your draft before updating chai.");
    install.mutate(data.available!, {
      onError: (error) =>
        refuse(
          error instanceof ApiError &&
            (error.status < 500 || error.code === "update_start")
            ? error.message
            : "Chai did not answer. Check Settings before trying again.",
        ),
    });
  }
  return (
    <>
      {phase !== "failed" && (
        <SiteLink url={data.release_url}>What's new</SiteLink>
      )}
      {phase ? (
        <Press busy={install.isPending && "Starting"} onClick={start}>
          Update now
        </Press>
      ) : (
        <SiteLink url={data.guide_url}>How to update</SiteLink>
      )}
    </>
  );
}
