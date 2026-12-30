import { useState } from "react";
import { Sheet } from "../../ui/Sheet";
import type { Application } from "../applications/data";
import { Questions, Requirements } from "./AskedFor";
import { PaperRow } from "./PaperRows";
import { papersOf, type Current } from "./papers";
import { useByChai } from "./sheets";

/** The papers and questions of an unfinished application. */
export default function Unfinished({
  app,
  current,
  asking,
  setAsking,
}: {
  app: Application;
  current: Current;
  asking: boolean;
  setAsking: (adding: boolean) => void;
}) {
  const { ask, asked } = useByChai(app);
  const papers = papersOf(app, current);
  const here = papers.filter((kind) => current[kind]?.complete).length;
  // A paper's row grows when it is read. What stands below is drawn after the
  // first read, so that no press lands on something that is moving away.
  const [read, setRead] = useState(false);
  if (!read && !current.loading) setRead(true);
  return (
    <>
      <Sheet
        title="Your papers"
        end={
          current.loading
            ? ""
            : papers.length > 0 && `${here} of ${papers.length} here`
        }
      >
        <div>
          <PaperRow app={app} kind="cv" current={current} onWrite={ask} />
          {read && <PaperRow app={app} kind="letter" current={current} />}
        </div>
        {read && (app.requirements.length > 0 || asking) && (
          <Requirements app={app} adding={asking} onAdding={setAsking} />
        )}
        {read && <Questions app={app} />}
      </Sheet>
      {asked}
    </>
  );
}
