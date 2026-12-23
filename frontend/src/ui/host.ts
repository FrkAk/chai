/** The address as the server keeps it (clean_address in backend/chai/addresses.py). */
export const cleanAddress = (url: string) =>
  url
    .trim()
    .replace(/[\t\n\r]/g, "")
    .replace(/\s/g, encodeURIComponent);

/**
 * The host of an address as the browser reads it, or null when chai could read
 * another one from the same text. The server refuses such an address too
 * (backend/chai/addresses.py).
 */
export function hostOf(address: string) {
  const url = cleanAddress(address);
  const typed = /^https?:\/\/([^/?#]+)/i.exec(url)?.[1];
  if (!typed || /[\\\p{Cc}]/u.test(url) || !URL.canParse(url)) return null;
  const name = typed.replace(/:\d*$/, "").toLowerCase();
  const { host, hostname } = new URL(url);
  // Letters of other alphabets become "xn--", but none may be replaced or left out.
  const plain = /[^\0-\x7f]/.test(name)
    ? name === name.normalize("NFKC") &&
      !/[@\u3002\p{Default_Ignorable_Code_Point}]/u.test(name)
    : name === hostname;
  return plain && !name.endsWith(".") ? host : null;
}
