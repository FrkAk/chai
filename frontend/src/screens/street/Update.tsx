import { useState, type ReactNode } from "react";
import type { Schema } from "../../api/client";
import { useDismissUpdate } from "../../query/updates";
import { pageInUse } from "../../shell/Main";
import { TextButton } from "../../ui/Button";
import { useOffline } from "../../ui/Frame";
import { useSlip } from "../../ui/Slip";

/** A known release stays available in Settings after its notice is hidden. */
export function Update({
  data,
  children,
}: {
  data: Schema<"UpdateStatus">;
  children?: ReactNode;
}) {
  return (
    <>
      <strong>Chai {data.available} is available.</strong>
      <span className="ch-acts">
        <a
          className="ch-link"
          href={data.release_url!}
          target="_blank"
          rel="noreferrer"
        >
          What's new
        </a>
        <a
          className="ch-link"
          href={data.guide_url}
          target="_blank"
          rel="noreferrer"
        >
          How to update
        </a>
        {children}
      </span>
    </>
  );
}

/** Wait for the first answer. A null decision keeps the notice away for this visit. */
export function UpdateNotice({
  initial,
}: {
  initial?: Schema<"UpdateStatus"> | null;
}) {
  const [data, setData] = useState(initial);
  if (data === undefined && initial !== undefined)
    setData(pageInUse() ? null : initial);
  const { say } = useSlip();
  const hide = useDismissUpdate();
  const offline = useOffline();
  if (!data?.notice || !data.available) return null;
  const version = data.available;
  return (
    <div className="ch-acts update-notice" aria-hidden={hide.isSuccess}>
      <Update data={data}>
        <TextButton
          disabled={offline}
          busy={hide.isPending && "Hiding"}
          onClick={() =>
            hide.mutate(version, {
              onError: () =>
                say({
                  text: "Could not hide this notice. Try again.",
                  stays: "refused",
                }),
            })
          }
        >
          Not now
        </TextButton>
      </Update>
    </div>
  );
}
