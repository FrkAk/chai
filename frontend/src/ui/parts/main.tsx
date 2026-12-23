// The pages of parts (parts.html): every shared part with invented data, the
// drawn ones and the states that are not drawn. Not part of the dashboard:
// open http://127.0.0.1:5173/parts.html under `npm run dev`.
import { StrictMode, useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";
import "../all.css";
import "./parts.css";
import { Dock, Header, OfflineLine, type Place } from "../Frame";
import { Slips } from "../Slip";
import { Doing } from "./Doing";
import { PuttingIn } from "./PuttingIn";
import { Reading } from "./Reading";
import { StatesDoing, StatesPuttingIn, StatesReading } from "./States";

const PAGES = {
  "parts-1-reading": Reading,
  "parts-2-doing": Doing,
  "parts-3-putting-in": PuttingIn,
  "states-1-reading": StatesReading,
  "states-2-doing": StatesDoing,
  "states-3-putting-in": StatesPuttingIn,
};
type Page = keyof typeof PAGES;

const PLACES: Place[] = [
  { id: "street", label: "Street", href: "#parts-1-reading" },
  { id: "desk", label: "Desk", href: "#parts-3-putting-in", count: 3 },
  { id: "jobs", label: "Jobs", href: "#parts-2-doing", count: 8 },
  { id: "cv", label: "Profile", href: "#states-1-reading" },
  { id: "more", label: "Settings", href: "#states-2-doing" },
];

/** Hears a new page in the address. */
function onPage(changed: () => void) {
  addEventListener("hashchange", changed);
  return () => removeEventListener("hashchange", changed);
}

/** The page the address names, inside the frame of every screen. */
function Parts() {
  const name = useSyncExternalStore(onPage, () => location.hash.slice(1));
  const page = (name in PAGES ? name : "parts-1-reading") as Page;
  const Shown = PAGES[page];
  const states = page.startsWith("states");
  const places = states
    ? PLACES.map((place) => (place.count ? { ...place, count: 128 } : place))
    : PLACES;
  return (
    <Slips>
      <Header
        places={places}
        here={states ? "jobs" : null}
        onSearch={() => undefined}
        onAdd={() => undefined}
      />
      {page === "parts-1-reading" && <OfflineLine />}
      <main className="ch-main">
        <Shown />
      </main>
      <Dock
        places={[...places.slice(0, -1), { ...places[4], label: "More" }]}
        here={states ? "jobs" : null}
      />
    </Slips>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Parts />
  </StrictMode>,
);
