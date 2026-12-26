import { useEffect, type ReactNode } from "react";
import { focusPage } from "../../shell/Main";
import { useTitle } from "../../shell/context";
import { href } from "../../shell/router";
import { film } from "../../ui/art";
import { dayWords } from "../../ui/days";
import { isoDay, named, plural } from "../../ui/format";
import { useStreetLight } from "../../ui/look";
import { Reel } from "../../ui/Reel";
import { jobOf, type Application } from "../applications/data";
import { useSentToday } from "./data";

/** One sheet on an empty desk, with the tea and the cat on its edge. */
export function ClearDesk({ children }: { children: ReactNode }) {
  const light = useStreetLight();
  return (
    <div className="ch-sheet window desk-done">
      <span className="sill" aria-hidden="true">
        <Reel className="r-tea" src={film("tea", light)} />
        <Reel className="r-cat" src={film("cat-orange", light)} />
      </span>
      <div className="in">{children}</div>
    </div>
  );
}

/** After the last ready application: what the person sent today, and home. */
export function AllSent({
  last,
  onLeave,
}: {
  last: Application;
  /** Its desk is opened, at the address that is open now. */
  onLeave: () => void;
}) {
  const sent = useSentToday().data ?? [];
  const names = [
    ...new Set(sent.map((app) => jobOf(app).company || jobOf(app).title)),
  ];
  useTitle("All sent");
  // The stamp that had the focus is gone, and the address is the same.
  useEffect(focusPage, []);
  return (
    <ClearDesk>
      <div>
        <div className="imprint">
          <span>Applied</span>
          {dayWords(isoDay(new Date(last.applied_at!)))}
        </div>
      </div>
      <h1 className="ch-sign-page">All sent</h1>
      <p>
        {sent.length > 0 &&
          `You sent ${plural(sent.length, "application")} today: ${named(names, 5)}. `}
        Nothing else is ready.
      </p>
      <div className="ch-acts">
        <a className="ch-btn main" href={href("street")}>
          Back to Street
        </a>
        <a
          className="ch-btn"
          href={href("application", { id: last.id })}
          onClick={onLeave}
        >
          Open the last one
        </a>
      </div>
    </ClearDesk>
  );
}
