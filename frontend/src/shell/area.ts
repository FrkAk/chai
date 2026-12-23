import type { ComponentType } from "react";
import type { PlaceIcon } from "../ui/Icon";

/** A page: its address, its name and where it belongs. */
export interface RouteDef {
  /** Segments of the hash; `:name` is a parameter. */
  path: string;
  /** Its name, in the title of the window and in the search. */
  title: string;
  /** Other words people look for it with. */
  words?: string;
  /** The place marked in the header and the dock. */
  place: PlaceIcon | null;
  /** The page one level up. */
  parent?: string;
  /** Its module, loaded when it is first opened. The default export has no props. */
  load: () => Promise<{ default: ComponentType }>;
}
export type Area = Record<string, RouteDef>;
