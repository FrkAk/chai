// What the frame offers a page: its actions, and the name of the page.
// .claude/rules/interface.md says how a page is built.
import { createContext, useContext, useEffect } from "react";

export interface ShellApi {
  demo: boolean;
  /** Open the sheet that adds a job. */
  addJob: () => void;
  /** Return to Review after keeping the job. */
  addFirstJob: () => void;
  /** Open the search. */
  search: () => void;
  signOut: () => void;
  /** The name of the page now: the one it set, or the one of its address. */
  title: string;
  /** The page's own name, or null for the one of its address. */
  setTitle: (title: string | null) => void;
}

export const ShellContext = createContext<ShellApi | null>(null);

export function useShell() {
  const shell = useContext(ShellContext);
  if (!shell) throw Error("useShell needs the shell.");
  return shell;
}

/**
 * The page's name, while it is shown: `useTitle(job.title)` on a page whose
 * address only says what kind it is ("Application").
 */
export function useTitle(title: string | null | undefined) {
  const setTitle = useContext(ShellContext)?.setTitle;
  useEffect(() => {
    setTitle?.(title || null);
  }, [setTitle, title]);
  useEffect(() => () => setTitle?.(null), [setTitle]);
}
