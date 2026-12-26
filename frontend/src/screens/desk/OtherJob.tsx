import { useState } from "react";
import { download } from "../../api/client";
import { isConflict } from "../../query/mutation";
import { navigate } from "../../shell/router";
import { Choice } from "../../ui/Choice";
import { useSlip } from "../../ui/Slip";
import { Asking } from "../applications/Asking";
import {
  jobOf,
  useRevisions,
  useUpload,
  type ApplicationRow,
  type Revision,
} from "../applications/data";
import { nameOf } from "../applications/words";
import type { StoredFile } from "./papers";
import { deskOf } from "./where";
import { currentOf } from "./queue";

/** Put the CV of this application on the desk of another one that waits. */
export default function OtherJob({
  cv,
  others,
  onClose,
}: {
  cv: StoredFile;
  others: ApplicationRow[];
  onClose: () => void;
}) {
  const [chosen, choose] = useState<ApplicationRow | null>(null);
  const versions = useRevisions(chosen?.id ?? "");
  const [papers, setPapers] = useState<Revision[] | null>(null);
  if (!papers && versions.isSuccess) setPapers(versions.data.items);
  const upload = useUpload();
  const { say } = useSlip();
  const changed =
    chosen &&
    !others.some(
      ({ id, version }) => id === chosen.id && version === chosen.version,
    );
  return (
    <Asking
      title="Use this CV for another job"
      action="Put it there"
      disabled={!chosen || !!changed || !papers}
      onSubmit={async () => {
        if (!chosen || !papers) return false;
        const { blob } = await download(`${cv.url}?inline=false`);
        await upload
          .mutateAsync({
            applicationId: chosen.id,
            kind: "cv",
            pdf: new File([blob], cv.name, { type: "application/pdf" }),
            previous: currentOf(papers, "cv"),
            destination: { app: chosen, papers },
          })
          .catch((error: unknown) => {
            if (isConflict(error)) {
              choose(null);
              setPapers(null);
            }
            throw error;
          });
        navigate(deskOf(chosen.id));
        say({
          text: (
            <>
              The CV lies on the desk of <strong>{nameOf(chosen)}</strong> now.
            </>
          ),
        });
      }}
      onClose={onClose}
    >
      <h2 className="ch-sign">For which job?</h2>
      <p>It stays here too. A CV that is there already is kept as a version.</p>
      {changed && (
        <p role="status">
          That application changed somewhere else. Choose a job again.
        </p>
      )}
      <Choice
        label="For which job?"
        options={others.map((other) => ({
          value: other.id,
          label: nameOf(other),
          hint: jobOf(other).title,
        }))}
        value={changed ? null : (chosen?.id ?? null)}
        onChange={(to) => {
          choose(others.find(({ id }) => id === to)!);
          setPapers(null);
        }}
      />
    </Asking>
  );
}
