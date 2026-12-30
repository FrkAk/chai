import { ApiError, type Schema } from "../../api/client";
import { useUpdateVersion } from "../../query/updates";
import { focusPage, onceGone } from "../../shell/Main";
import { Button, TextButton } from "../../ui/Button";
import { keepAgain, someUnkept } from "../../ui/drafts";
import { useOffline } from "../../ui/Frame";
import { SiteLink } from "../../ui/SiteLink";
import { useSlip } from "../../ui/Slip";

type Release = Schema<"UpdateStatus">;

/** The same release and recovery instructions on Street and in Settings. */
export function releaseWords(data: Release, street = false) {
  return data.installation === "failed" ? (
    <>
      <strong id="update-failed">Could not update to {data.available}.</strong>{" "}
      Chai {data.running} is still running. To try again and see why, run{" "}
      <code>uv run chai update</code> in the chai folder.
    </>
  ) : (
    <>
      <strong>Chai {data.available} is available.</strong>
      {street &&
        data.installation === "ready" &&
        " The update saves a backup and restarts chai."}
    </>
  );
}

/** Street offers text actions. Settings keeps the release after Not now. */
export function Update({ data, street }: { data: Release; street?: boolean }) {
  const install = useUpdateVersion("now");
  const hide = useUpdateVersion("dismiss");
  const offline = useOffline();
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
  if (phase && phase !== "ready" && phase !== "failed") {
    const steps = {
      preparing: "Preparing the update…",
      backup: "Saving your backup…",
      restarting: "Restarting chai…",
    };
    return <strong aria-hidden="true">{steps[phase]}</strong>;
  }
  const actions = (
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
  if (street)
    return (
      <>
        {actions}
        <TextButton
          disabled={offline}
          busy={hide.isPending && "Hiding"}
          onClick={({ currentTarget }) => {
            onceGone(currentTarget, focusPage);
            hide.mutate(data.available!, {
              onError: () => refuse("Could not hide this notice. Try again."),
            });
          }}
        >
          Not now
        </TextButton>
      </>
    );
  return (
    <>
      <span>{releaseWords(data)}</span>
      <span className="ch-acts">{actions}</span>
      {phase === "ready" && (
        <span>
          Chai gets the new version from GitHub, npm and PyPI, saves a backup
          and restarts.
        </span>
      )}
    </>
  );
}
