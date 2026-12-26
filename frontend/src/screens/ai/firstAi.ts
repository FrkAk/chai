// The answer of the first steps to "Which AI may chai ask?". It is kept as a
// draft of this browser and allows nothing: it only says which program is
// proposed on the pages that ask before they send something.
import { forgetDraft, keepDraft, peekDraft } from "../../ui/drafts";
import type { Provider } from "./programs";

const KEY = "first-steps:ai";
interface FirstAi {
  /** Null: they went on with one that cannot be asked yet. */
  provider: Provider | "none" | null;
  /** The account that stood beside it. */
  account: string | null;
}

export const keepFirstAi = (answer: FirstAi) => keepDraft(KEY, answer);
/** Forget it: what is said about the job checks later counts instead. */
export const forgetFirstAi = () => forgetDraft(KEY);
/** The answer, or null as long as nobody gave one here. */
export const firstAi = () =>
  peekDraft<FirstAi>(KEY, { provider: null, account: null });
