// What a failed write says. Apart from save.ts, so that a page without a form
// does not load the forms.
import { ApiError } from "../../api/client";
import { saveFailureTitle } from "./model";
import type { Failure } from "../ai/programs";

/** A failed write in plain words. `partly`: something was kept before it. */
export function failure(error: Error, partly = false): Failure {
  const { at } = error as { at?: string };
  return {
    what: saveFailureTitle(error, partly),
    help: [
      at && `It stopped at ${at}.`,
      error instanceof ApiError && error.status < 500
        ? error.fields.join(" ") || error.message
        : "What you typed is still here. Try again.",
    ]
      .filter(Boolean)
      .join(" "),
  };
}
