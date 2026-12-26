// When a person opened an employer's site from the desk, in this browser. It
// is asked about once; chai cannot see what happened there.
const KEY = "chai-opened-site";
/** Who is back sooner has only looked. */
const LOOKED_MS = 60_000;

/** Remember that the site of an application is open now. */
export function openedSite(id: string) {
  try {
    localStorage.setItem(KEY, JSON.stringify({ id, at: Date.now() }));
  } catch {
    // Without storage nothing is asked.
  }
}

/** When it was opened, if there is still something to ask. */
export function siteOpened(id: string, now = Date.now()): number | null {
  try {
    const kept = JSON.parse(localStorage.getItem(KEY) ?? "null");
    return kept?.id === id && now - kept.at > LOOKED_MS ? kept.at : null;
  } catch {
    return null;
  }
}

/** It was asked, or stamped: not again until the site is opened again. */
export function forgetSite() {
  try {
    localStorage.removeItem(KEY);
  } catch {
    // Nothing was kept either.
  }
}
