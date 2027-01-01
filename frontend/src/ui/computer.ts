// Whether this page is open on the computer that runs chai. No React.

/** The host of this page; the unit tests have none. */
const host = () => globalThis.location?.hostname ?? "localhost";

/** Whether a page at this host is open on the computer that runs chai. */
export const isHere = (at = host()) =>
  /^(localhost|chai\.localhost|127(\.\d+){3}|\[::1\])$/.test(at);

/**
 * The computer that runs chai, inside a sentence: "Saved on this computer". For
 * a phone it is another one.
 */
export const thisComputer = (at = host()) =>
  isHere(at) ? "this computer" : "the computer chai runs on";

/** What to look at when chai does not answer another device. */
export const AWAKE =
  "Is the computer that runs chai awake? Is this device in the same network?";

export const DEMO_DURATION = "Kept until you stop the demo.";

/** Where a job stays, or how long it stays in the demo. */
export const savedOn = (demo: boolean) =>
  demo ? DEMO_DURATION : `Saved on ${thisComputer()}`;
