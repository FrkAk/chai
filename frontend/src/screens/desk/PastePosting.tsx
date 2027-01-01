import { api, call } from "../../api/client";
import { Field, Textarea } from "../../ui/Field";
import type { Application } from "../applications/data";
import { usePasteAd } from "./data";
import { Typing } from "./Typing";

/** Put the text of an ad in that chai could not read by itself. */
export default function PastePosting({
  app,
  draftKey,
  onOpen,
  onClose,
}: {
  app: Application;
  draftKey: string;
  onOpen: () => void;
  onClose: () => void;
}) {
  const paste = usePasteAd(app);
  return (
    <Typing
      title="Paste the ad"
      what="This ad"
      draftKey={draftKey}
      start=""
      refuses={(words) => !words.trim()}
      read={async () => {
        const { posting, version } = await call(
          api.GET("/api/v1/jobs/{job_id}", {
            params: { path: { job_id: app.job_id } },
          }),
        );
        return { words: posting ?? "", stored: version };
      }}
      write={(posting, version) => paste.mutateAsync({ posting, version })}
      onOpen={onOpen}
      onClose={onClose}
    >
      {(words, type) => (
        <Field label="The text of the ad" hint="As it stands on their site.">
          <Textarea
            rows={12}
            value={words}
            onChange={(event) => type(event.target.value)}
          />
        </Field>
      )}
    </Typing>
  );
}
