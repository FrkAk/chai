// Signing out leaves nothing of the person in this browser: no draft, and
// nothing that a page still holds in its memory, here and in other windows.
import { endDrafts } from "../ui/drafts";

const windows = new BroadcastChannel("chai-signed-out");

/** Forget the drafts and load the page again, which also stops what it asked for. */
function leave() {
  endDrafts();
  location.reload();
}
windows.addEventListener("message", leave);

/** The session has ended, and with it that of every other window. */
export function signedOut() {
  windows.postMessage(null);
  leave();
}
