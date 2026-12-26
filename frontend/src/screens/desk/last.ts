// The desk a person worked at last, in this browser.
const KEY = "chai-desk";

/** The application that was open last, if any. */
export function lastDesk() {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

/** Remember the application that is open now. */
export function rememberDesk(id: string) {
  try {
    localStorage.setItem(KEY, id);
  } catch {
    // Without storage the desk opens at the most urgent application.
  }
}
