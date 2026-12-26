// The addresses of a desk and of what else lies on it.
import { href } from "../../shell/router";
import type { Kind } from "./papers";

/** The desk of an application. */
export const deskOf = (id: string) => href("application", { id });
/** What else lies on a desk than its papers, as its address says. */
export type Looking = "cv" | "letter" | "writing" | "papers";
/** A desk with something else on it. */
export const lookAt = (id: string, look: Looking) =>
  href("application", { id }, { look });
/** Open the hints beside a paper, or in front of it on a phone. */
export const hintsOf = (id: string, look: Kind) =>
  href("application", { id }, { look, tab: "look" });
