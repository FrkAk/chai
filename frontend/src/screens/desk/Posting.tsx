import { useState } from "react";
import { JobText } from "../../ui/JobText";
import { Button } from "../../ui/Button";
import { peekDraft } from "../../ui/drafts";
import { dayName, isoDay } from "../../ui/format";
import { Sheet } from "../../ui/Sheet";
import { Trouble } from "../../ui/Trouble";
import { jobOf, type Application } from "../applications/data";
import { languageOf } from "../applications/words";
import { sheet } from "./sheets";

const PastePosting = sheet("Paste the ad", () => import("./PastePosting"));

/** Another window can supply the ad while the person is still pasting it. */
function AdBody({ app }: { app: Application }) {
  const [pasting, setPasting] = useState(false);
  const { title, posting } = jobOf(app);
  const has = !!posting.trim();
  const draftKey = `ad-${app.job_id}`;
  const empty = { words: "" };
  const draft = peekDraft(draftKey, { was: empty, typed: empty });
  return (
    <>
      {!has && (
        <Trouble short="Chai has no text for this ad.">
          <br />
          Paste it, so your CV can answer it.
        </Trouble>
      )}
      {(!has || draft) && (
        <Button onClick={() => setPasting(true)}>
          {draft ? "Continue pasting" : "Paste the ad"}
        </Button>
      )}
      {has && <JobText text={posting} title={title} lang={languageOf(app)} />}
      {pasting && (
        <PastePosting
          app={app}
          draftKey={draftKey}
          onOpen={() => setPasting(true)}
          onClose={() => setPasting(false)}
        />
      )}
    </>
  );
}

/** The job ad in its own words and its own language. */
export default function JobAd({
  app,
  found,
}: {
  app: Application;
  /** Say when it was found. */
  found?: boolean;
}) {
  const { posting } = jobOf(app);
  const day = (app.job as { created_at?: string }).created_at;
  const has = !!posting.trim();
  return (
    <Sheet
      title="Job ad"
      end={found && has && day && `Found ${dayName(isoDay(new Date(day)))}`}
      stays
    >
      <AdBody app={app} />
    </Sheet>
  );
}
