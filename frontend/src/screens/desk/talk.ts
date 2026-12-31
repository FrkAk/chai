import { createContext } from "react";

/** Open the talk, optionally at a question on this desk. */
export const AskChai = createContext<((id?: string) => void) | null>(null);
