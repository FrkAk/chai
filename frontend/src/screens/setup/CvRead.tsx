import { useState } from "react";
import { href } from "../../shell/router";
import { openDraft, useBringing } from "../profile/reading";

/**
 * The old CV that an AI reads while the person goes on, and the news of it. The
 * first line keeps the room of the second one, so that nothing moves then.
 */
export default function CvRead({ step }: { step: string }) {
  useState(openDraft);
  const cv = useBringing();
  const read = cv.step === "check";
  // It stays in the page: a new region is not read aloud.
  return (
    <div role="status" className="news">
      {read || cv.failure ? (
        <p>
          {read ? "Chai has read your CV." : "Your CV was not read."}{" "}
          <a
            className="ch-link"
            href={href("import", {}, { from: "setup", step })}
          >
            {read ? "Look over it" : "See why"}
          </a>
          {step === "done" && read && " Only saved facts count."}
        </p>
      ) : (
        cv.step === "read" && (
          <p>Reading your CV.{step === "done" && " Only saved facts count."}</p>
        )
      )}
    </div>
  );
}
