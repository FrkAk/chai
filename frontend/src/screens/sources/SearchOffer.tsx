import { useState } from "react";
import { href } from "../../shell/router";
import { TextButton } from "../../ui/Button";
import { completeSources } from "./model";
import { useSources } from "./queries";

/** A saved search, even a paused one, ends the offer on both pages. */
export default function SearchOffer() {
  const { data } = useSources();
  const [hidden, hide] = useState(() => {
    try {
      return localStorage.getItem("chai-hide-search-offer") === "yes";
    } catch {
      return false;
    }
  });
  if (
    hidden ||
    !data ||
    !completeSources(data.items, data.total) ||
    data.items.some((s) => s.kind === "sites")
  )
    return null;
  return (
    <div className="ch-sheet">
      <div className="in">
        <div className="ch-row wrap">
          <p className="grow">Search job sites for each of your job titles.</p>
          <span className="ch-acts">
            <a className="ch-btn" href={href("names")}>
              Set up searches
            </a>
            <TextButton
              onClick={() => {
                hide(true);
                try {
                  localStorage.setItem("chai-hide-search-offer", "yes");
                } catch {
                  /* Without storage it stays hidden for this visit. */
                }
              }}
            >
              Hide this suggestion
            </TextButton>
          </span>
        </div>
      </div>
    </div>
  );
}
