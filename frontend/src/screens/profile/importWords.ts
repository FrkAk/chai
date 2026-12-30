// What bringing in a CV says of the AI programs and of everything that can go
// wrong. Pure: tests/profile-display.test.mjs.
import type { Schema } from "../../api/client.ts";
import {
  CHOICE_CHANGED,
  CODEX_WARNING,
  NO_MODEL,
  DETAILS,
  PROGRAMS,
  type Failure,
  type Provider,
  type Uses,
} from "../ai/programs.ts";

/** chai ended, or the page was loaded again, before the AI was done. */
export const INTERRUPTED: Failure = {
  what: "Reading your CV was interrupted.",
  help: "Your text is still here, and nothing was added to your profile. Press “Try again” when you want to go on. Chai asks you before it sends anything.",
};

/** Why the AI did not read the CV, by the code of the service. */
export function readRefused(
  {
    code,
    details,
    message,
  }: { code?: string; details?: unknown; message?: string },
  provider: Provider,
  effort?: Uses["effort"],
): Failure {
  const { name } = PROGRAMS[provider];
  const reset = (details as { reset?: string } | null)?.reset;
  const nothing = "Nothing was kept or changed.";
  switch (code) {
    case "cv_changed":
      return {
        what: "The text that would go has changed.",
        help: "Nothing was sent. Try again to check the new text.",
      };
    case "interrupted":
      return INTERRUPTED;
    case "timeout":
      return {
        what: "It took longer than 15 minutes.",
        help:
          effort && effort !== "low"
            ? `A lower effort is faster. ${nothing}`
            : nothing,
      };
    case "pending_quota":
      return {
        what: "The limit of your plan is reached.",
        help: reset
          ? `It works again at ${reset}.`
          : "It works again when your plan is free.",
      };
    case "codex_warning":
      return CODEX_WARNING;
    case "model_unavailable":
      return NO_MODEL;
    case "signed_out":
      return {
        what: `${name} is signed out.`,
        help: "Sign in, then try again.",
      };
    case "account_changed":
      if (provider === "antigravity") return DETAILS.antigravity.changed;
      return {
        what: `${name} does not show the sign-in you allowed.`,
        help: "Nothing was sent. Look at the account, then allow it again.",
      };
    case "choice_changed":
      return message
        ? { what: message, help: "Nothing was sent." }
        : CHOICE_CHANGED;
    case "not_installed":
      return {
        what: `Chai did not find ${name}.`,
        help: "Install it on the computer chai runs on, then try again.",
      };
    case "update_required":
      return {
        what: `This ${name} is too old for chai.`,
        help: "Update it, then try again.",
      };
    case "login_check_failed":
      return {
        what: `Chai could not see whether ${name} is signed in.`,
        help: "Nothing was sent. Try again in a moment.",
      };
    case "automation_paused":
      return {
        what: "Automatic work is paused.",
        help: "Nothing was sent. Start it again in Settings, then try again.",
      };
    case "already_reading":
      return {
        what: "Chai is already reading a CV.",
        help: "Only one at a time. Wait until it is done.",
      };
    case "unusable_answer":
      return {
        what: `Chai could not use the answer of ${name}.`,
        help: nothing,
      };
    case "unavailable":
      return {
        what: "Chai cannot ask an AI here right now.",
        help: nothing,
      };
    default:
      return { what: "Chai did not get an answer.", help: nothing };
  }
}

/** Why chai could not take the text out of a file. */
export function fileRefused({
  code,
  message,
}: {
  code?: string;
  message: string;
}): string {
  switch (code) {
    case "file_size":
    case "request_size":
      return "This file is too big. The limit is 20 MB.";
    case "legacy_doc":
      return "This is an old Word file. Save it as .docx or PDF, then add it again.";
    case "cv_protected":
      return "This file has a password. Save it without one, then add it again.";
    case "cv_damaged":
      return "Chai cannot open this file. It may be damaged. Copy its text and paste it.";
    case "cv_format":
      return "Chai cannot read this kind of file. Use PDF, Word or text.";
    case undefined:
      return "Chai did not answer. Try again.";
    default:
      return message;
  }
}

/** What is missing in the text of a file, or null when it is all there. */
export function fileGaps({ empty_pages: empty, cut, text }: Schema<"CVText">) {
  if (!text.trim())
    return "Chai found no text in this file. It may be a picture of a page. Type or paste the text.";
  const pages =
    empty.length === 1
      ? `Page ${empty[0]} has no text and may be a picture.`
      : `Pages ${empty.slice(0, -1).join(", ")} and ${empty.at(-1)} have no text and may be pictures.`;
  return (
    [
      empty.length > 0 && `${pages} Type what is missing.`,
      cut && "The file is longer than chai can take. The end is missing.",
    ]
      .filter(Boolean)
      .join(" ") || null
  );
}
