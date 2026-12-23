// The address agents and upload links use (CHAI_PUBLIC_URL) against the
// one this browser opened. No React: tested directly (tests/shell.test.mjs).

import { isHere } from "../ui/computer.ts";

/**
 * What to tell the owner when the dashboard is open at an address the public
 * URL does not name. The server answers only at loopback names and the public
 * URL's host, so that leaves another scheme, such as https://chai.example.org
 * behind a proxy while agents are sent to http://chai.example.org; null when
 * they agree or the browser runs on the server.
 */
export function addressNotice(
  publicOrigin: string | null | undefined,
  here: string,
) {
  if (!publicOrigin) return null;
  let browser: URL;
  let advertised: URL;
  try {
    browser = new URL(here);
    advertised = new URL(publicOrigin);
  } catch {
    return null;
  }
  if (browser.origin === advertised.origin) return null;
  if (isHere(browser.hostname)) return null;
  return {
    used: advertised.origin,
    fix: `CHAI_PUBLIC_URL=${browser.origin}`,
  };
}
