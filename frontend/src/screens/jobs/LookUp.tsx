import type { Schema } from "../../api/client";
import { readLookup, searchLine } from "../ai/CompanySearch";
import { OnePress } from "../ai/OnePress";

/** A press that looks up the company of this job, and what goes for that. */
export default function LookUp({
  job_id,
  look,
  send,
  onClose,
}: {
  job_id: string;
  look: boolean;
  send: (change: Schema<"LookupChange">) => Promise<unknown>;
  onClose: () => void;
}) {
  return (
    <OnePress
      title="Look up this company"
      verb="Look it up"
      look={look}
      touches={[]}
      read={async (_, signal) => {
        const text = await readLookup(job_id, signal);
        return { ...text, sent: text.sent ?? "" };
      }}
      stopped={(text) =>
        text.running && <p role="status">{searchLine(text)}</p>
      }
      send={({ digest }, provider, { account, login_version }) =>
        send({
          action: "check",
          job_id,
          digest,
          provider,
          account,
          login_version: login_version ?? null,
        })
      }
      onClose={onClose}
      onSent={onClose}
    >
      <p>This uses your plan. Other sites may see the search words.</p>
    </OnePress>
  );
}
