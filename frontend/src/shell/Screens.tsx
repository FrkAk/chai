import { Waiting } from "../ui/Trouble";
import type { RouteDef } from "./area";
import { Boundary } from "./Broken";
import { part } from "./part";
import { ROUTES, type RouteId } from "./routes";

const waiting = (
  <main className="ch-main">
    <Waiting>Opening the page</Waiting>
  </main>
);
const PAGES = Object.fromEntries(
  Object.entries<RouteDef>(ROUTES).map(([id, { load }]) => [
    id,
    part(load, waiting),
  ]),
);

/** Start loading the code of a page before it is opened. */
export function preload(id: RouteId) {
  void PAGES[id].load().catch(() => {
    // The page says so when it is opened.
  });
}

/** The page of an address, or why it is not here. */
export function Screen({ id, pageKey }: { id: RouteId; pageKey: string }) {
  const Page = PAGES[id];
  return (
    <Boundary page={pageKey}>
      <Page key={pageKey} />
    </Boundary>
  );
}
