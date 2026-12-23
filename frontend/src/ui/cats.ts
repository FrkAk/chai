import type { Coat } from "./art";

/** Every coat. */
export const COATS: readonly Coat[] = ["orange", "grey", "white", "dark"];

/** The cat on the desk of an application: always the same one. */
export const coatOf = (id: string) =>
  COATS[[...id].reduce((sum, one) => sum + one.charCodeAt(0), 0) % 4];
