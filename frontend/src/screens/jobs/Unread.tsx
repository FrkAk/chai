import { useRef } from "react";
import { ApiError } from "../../api/client";
import { useAddJob } from "../../query/shell";
import { onceGone } from "../../shell/Main";
import { Address } from "../../ui/Address";
import { Button } from "../../ui/Button";
import { useOffline } from "../../ui/Frame";
import { hostOf } from "../../ui/host";
import { AdLink } from "../../ui/SiteLink";
import { NotDone } from "../../ui/Trouble";
import { once } from "./JobCard";
import type { Job } from "./model";
import type { OpenSheet } from "./sheets";

/** Why the ad was not loaded. */
function notLoaded(error: Error) {
  if (!(error instanceof ApiError)) return null;
  return error.code === "blocked_site"
    ? "This site does not let chai read its ads. Paste the text instead."
    : error.fields[0] || error.message;
}

/** An ad without its text: its address, and the press that opens it. */
export default function Unread({
  job,
  url,
  open,
}: {
  job: Job;
  url: string;
  open: OpenSheet;
}) {
  const offline = useOffline();
  const load = useAddJob();
  const box = useRef<HTMLDivElement>(null);
  const clear = !!hostOf(url);
  const tried = load.data?.needs_text || !!job.metadata.extraction;
  function press() {
    const empty = {
      draft: "",
      posting: "",
      title: "",
      company: "",
      location: "",
    };
    // The button goes once the text is there, also without an answer.
    onceGone(box.current, () =>
      document.getElementById("job-title")?.focus({ preventScroll: true }),
    );
    load.mutate({ ...empty, url });
  }
  return (
    <>
      <div ref={box} className="ch-trouble">
        <div className="stack s">
          <strong>
            {tried
              ? "Chai could not read this ad."
              : "Chai has not opened this ad yet."}
          </strong>
          <span>
            {!clear
              ? "Chai does not open this address, because it can be read in two ways."
              : tried
                ? "Open it on their site and paste its text here, or try again."
                : "Look at its address. If it looks right, chai loads the ad from there."}
          </span>
          <Address url={url} />
          <div className="ch-acts">
            {clear && (
              <Button
                disabled={offline}
                busy={load.isPending && "Loading"}
                onClick={once(press)}
              >
                {tried ? "Try again" : "Load the ad"}
              </Button>
            )}
            <Button
              disabled={offline}
              onClick={() => open({ kind: "correct", job })}
            >
              Paste the full text
            </Button>
            <AdLink job={job} aria-keyshortcuts="O" />
          </div>
        </div>
      </div>
      {load.error && (
        <NotDone
          error={load.error}
          what="It is not loaded."
          unsure="The ad may still come. If it does not, load it again."
        >
          {notLoaded(load.error)}
        </NotDone>
      )}
    </>
  );
}
