// What the desk says while chai puts a CV together. No React:
// tests/desk.test.mjs runs it directly.
import { ApiError, type Schema } from "../../api/client.ts";
import { thisComputer } from "../../ui/computer.ts";
import { plural } from "../../ui/format.ts";
import { refusal } from "../applications/words.ts";
import {
  CHOICE_CHANGED,
  CODEX_WARNING,
  NO_MODEL,
  DETAILS,
  PROGRAMS,
  type Failure,
  type Provider,
} from "../ai/programs.ts";

/** Why it cannot start for this application. */
export const BLOCKED: Record<
  NonNullable<Schema<"CVPreview">["blocked"]>,
  Failure
> = {
  no_ad_text: {
    what: "Chai has no text for this ad.",
    help: "Paste the ad first, so your CV can answer it.",
  },
  no_facts: {
    what: "The CV needs a checked job, project or degree.",
    help: "Check one in Profile, then come back.",
  },
  no_selected_heading: {
    what: "The CV needs a checked job, project or degree.",
    help: "Tick a job, project or degree marked “Ask first”.",
  },
  browser_missing: {
    what: "Chai needs Chrome to make the PDF, and did not find it.",
    help: "Install Chrome on the computer chai runs on, or add your own PDF.",
  },
  unavailable: {
    what: `Chai cannot put a CV together on ${thisComputer()}.`,
    help: "Add your own PDF.",
  },
  closed: {
    what: "This application is closed.",
    help: "Open it again first.",
  },
  unsupported_text: {
    what: "One word in your name is too long to print.",
    help: "Check your name in Profile, then come back.",
  },
};

/** Why it stopped, by the code of the service. */
export function failure(
  {
    code,
    reset,
    can_make_pdf,
  }: Pick<Schema<"CVRun">, "code" | "reset" | "can_make_pdf">,
  provider: Provider,
): Failure {
  const { name } = PROGRAMS[provider];
  switch (code) {
    case "pending_quota":
      return {
        what: "The limit of your plan is reached.",
        help: reset
          ? `Your plan is free again at ${reset}. Start again then.`
          : "Start again when your plan is free.",
      };
    case "codex_warning":
      return CODEX_WARNING;
    case "model_unavailable":
      return NO_MODEL;
    case "signed_out":
      return {
        what: `${name} is signed out.`,
        help: "Sign in, then start again.",
      };
    case "account_changed":
      if (provider === "antigravity") return DETAILS.antigravity.changed;
      return {
        what: `${name} does not show the sign-in you allowed.`,
        help: "Look at the account, then allow it again.",
      };
    case "not_installed":
      return {
        what: `Chai did not find ${name}.`,
        help: "Install it on the computer chai runs on, then start again.",
      };
    case "update_required":
      return {
        what: `This ${name} is too old for chai.`,
        help: "Update it, then start again.",
      };
    case "login_check_failed":
      return {
        what: `Chai could not see whether ${name} is signed in.`,
        help: "Nothing was sent. Start again in a moment.",
      };
    case "no_heading":
      return {
        what: "The draft has no job, project or degree.",
        help: "Start again. Your wish can say which one to include.",
      };
    case "timeout":
      return {
        what: "It took too long, so chai stopped it.",
        help: can_make_pdf
          ? "The text is kept."
          : "Nothing was kept. Start again.",
      };
    case "facts_changed":
      return {
        what: "Your profile has changed since you started.",
        help: "Start again, with the facts as they are now.",
      };
    case "missing_glyph":
      return {
        what: "The PDF fonts cannot print some characters.",
        help: "The draft is kept. Install a font for this script before printing again.",
      };
    case "pdf_failed":
      return {
        what: "The PDF could not be made.",
        help: "The text is kept. Try the small browser in the Start guide, then make the PDF again.",
      };
    case "pdf_text_mismatch":
      return {
        what: "The PDF does not match the text of your CV.",
        help: "The text is kept. Start again, or add your own PDF.",
      };
    case "too_long":
      return {
        what: "The CV is longer than two pages.",
        help: "Start again. Your wish can say what to keep short.",
      };
    default:
      return {
        what: "This did not work just now.",
        help: "Your papers are as they were. Start again, or add your own PDF.",
      };
  }
}

/** What an interrupted one left, and what to press. */
export const interrupted = (canMakePdf: boolean): Failure => ({
  what: "Chai was closed before the new CV was done.",
  help: canMakePdf
    ? "The text is kept. Press “Make the PDF again” to go on from there."
    : "Your papers are as they were, and nothing is running now. Press “Start again” when you want it.",
});

/** Why it did not start. */
export function startRefused(error: unknown, provider: Provider): Failure {
  if (!(error instanceof ApiError))
    return {
      what: "Chai did not answer.",
      help: "It may have started anyway. Close this and look before you try again.",
    };
  if (error.code === "changed")
    return {
      what: "Something here has changed meanwhile.",
      help: "Nothing was sent. Look at it again, then allow it.",
    };
  if (error.code === "choice_changed") return CHOICE_CHANGED;
  if (error.code === "busy")
    return {
      what: "Chai is putting another CV together.",
      help: "Only one at a time. Wait until it is done.",
    };
  if (Object.hasOwn(BLOCKED, error.code) && error.code !== "unavailable")
    return BLOCKED[error.code as keyof typeof BLOCKED];
  if (error.status === 422)
    return { what: "Not started.", help: refusal(error) };
  return failure(
    { code: error.code, reset: null, can_make_pdf: false },
    provider,
  );
}

/** Explain which words the writer will use and which facts stay out. */
export function leftOut({
  left_out: out,
}: Pick<Schema<"CVPreview">, "left_out">) {
  const are = (count: number) => (count === 1 ? "is" : "are");
  return [
    out.unchecked > 0 &&
      `${plural(out.unchecked, "fact")} ${are(out.unchecked)} not checked yet and ${out.unchecked === 1 ? "stays" : "stay"} out.`,
    out.no_dates > 0 &&
      `${plural(out.no_dates, "line")} without dates ${out.no_dates === 1 ? "stays" : "stay"} out.`,
  ].filter((line) => typeof line === "string");
}
